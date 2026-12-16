"""Local-only Vietnamese chat screenshot OCR (3-tier offline pipeline):
1) Tier 1: Local Ollama Vision (default: qwen3-vl:2b on 127.0.0.1:11434) with smart empty-content retry.
2) Tier 2: Local Tesseract OCR CLI (`vie+eng` when installed; cross-platform Linux/macOS/Windows).
3) Tier 3: Zero-download offline Windows WinRT OcrEngine (100% local, zero cloud calls).

Privacy invariants:
- Connects ONLY to localhost (127.0.0.1 / localhost / [::1]) or local OS binaries/WinRT API.
- Never sends images to external servers; never logs image contents or extracted chat text.
- Never mutates calendar directly; returns transcribed text for mandatory user review.
"""

from __future__ import annotations

import base64
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import unicodedata
from contextlib import suppress
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import urlparse

from slotmend.contracts import OcrExtractResult

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_OCR_MODEL = "qwen3-vl:2b"
MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MiB
MAX_BATCH_IMAGES = 10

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
$PreprocessedPath = $null

try {
    Add-Type -AssemblyName System.Drawing
    $srcBmp = [System.Drawing.Bitmap]::new($ImgPath)
    try {
        $w = $srcBmp.Width
        $h = $srcBmp.Height
        # Fast 16x16 grid luminance probe to detect dark-mode & low-contrast glare themes
        $sumLuma = 0.0
        $minLuma = 255.0
        $maxLuma = 0.0
        $samples = 0
        $stepX = [Math]::Max(1, [int]($w / 16))
        $stepY = [Math]::Max(1, [int]($h / 16))
        for ($y = 0; $y -lt $h; $y += $stepY) {
            for ($x = 0; $x -lt $w; $x += $stepX) {
                $px = $srcBmp.GetPixel($x, $y)
                $luma = (0.299 * $px.R + 0.587 * $px.G + 0.114 * $px.B)
                $sumLuma += $luma
                if ($luma -lt $minLuma) { $minLuma = $luma }
                if ($luma -gt $maxLuma) { $maxLuma = $luma }
                $samples++
            }
        }
        $avgLuma = if ($samples -gt 0) { $sumLuma / $samples } else { 255.0 }
        $isDark = ($avgLuma -lt 120.0)
        $scale = if ($w -lt 680) { 2 } else { 1 }

        if ($isDark -or $scale -gt 1) {
            $dstW = [int]($w * $scale)
            $dstH = [int]($h * $scale)
            $dstBmp = [System.Drawing.Bitmap]::new($dstW, $dstH, [System.Drawing.Imaging.PixelFormat]::Format24bppRgb)
            try {
                $g = [System.Drawing.Graphics]::FromImage($dstBmp)
                try {
                    $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
                    $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::HighQuality
                    $g.PixelOffsetMode = [System.Drawing.Drawing2D.PixelOffsetMode]::HighQuality
                    $rect = [System.Drawing.Rectangle]::new(0, 0, $dstW, $dstH)
                    if ($isDark) {
                        # Convert dark-mode UI to crisp dark-on-light grayscale while preserving diacritic strokes
                        $c = 1.10
                        $rw = -0.299 * $c
                        $gw = -0.587 * $c
                        $bw = -0.114 * $c
                        $offset = 1.05
                        $matrix = [System.Drawing.Imaging.ColorMatrix]::new(@(
                            [float[]]@($rw, $rw, $rw, 0, 0),
                            [float[]]@($gw, $gw, $gw, 0, 0),
                            [float[]]@($bw, $bw, $bw, 0, 0),
                            [float[]]@(0,   0,   0,   1, 0),
                            [float[]]@($offset, $offset, $offset, 0, 1)
                        ))
                        $attrs = [System.Drawing.Imaging.ImageAttributes]::new()
                        try {
                            $attrs.SetColorMatrix($matrix)
                            $g.DrawImage($srcBmp, $rect, 0, 0, $w, $h, [System.Drawing.GraphicsUnit]::Pixel, $attrs)
                        } finally {
                            $attrs.Dispose()
                        }
                    } else {
                        $g.DrawImage($srcBmp, $rect, 0, 0, $w, $h, [System.Drawing.GraphicsUnit]::Pixel)
                    }
                } finally {
                    $g.Dispose()
                }
                $PreprocessedPath = "$ImgPath.prep.png"
                $dstBmp.Save($PreprocessedPath, [System.Drawing.Imaging.ImageFormat]::Png)
            } finally {
                $dstBmp.Dispose()
            }
        }
    } finally {
        $srcBmp.Dispose()
    }
} catch {
    # Fallback cleanly to raw input path if GDI+ preprocessing is unavailable
    $PreprocessedPath = $null
}

$TargetPath = if ($PreprocessedPath -and (Test-Path $PreprocessedPath)) { $PreprocessedPath } else { $ImgPath }

try {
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

    $file = Await-WinRT ([Windows.Storage.StorageFile]::GetFileFromPathAsync($TargetPath)) ([Windows.Storage.StorageFile])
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
} finally {
    if ($PreprocessedPath -and (Test-Path $PreprocessedPath)) {
        Remove-Item -LiteralPath $PreprocessedPath -Force -ErrorAction SilentlyContinue
    }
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


def find_tesseract_executable() -> str | None:
    override = os.environ.get("SLOTMEND_TESSERACT_PATH", "").strip()
    if override and Path(override).is_file():
        return override
    return shutil.which("tesseract")


def get_tesseract_languages(exe: str | None = None) -> set[str]:
    binary = exe or find_tesseract_executable()
    if not binary:
        return set()
    try:
        proc = subprocess.run(
            [binary, "--list-langs"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5.0,
            check=False,
        )
        if proc.returncode != 0:
            return set()
        langs: set[str] = set()
        for line in proc.stdout.splitlines():
            tok = line.strip().lower()
            if tok and not tok.startswith("list of available"):
                langs.add(tok)
        return langs
    except Exception:
        return set()


def is_tesseract_available() -> bool:
    return find_tesseract_executable() is not None


def _is_local_port_open(url: str, timeout_s: float = 0.06) -> bool:
    parsed = urlparse(url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        with socket.create_connection((host, port), timeout=timeout_s):
            return True
    except OSError:
        return False


def is_vision_ocr_available(timeout_s: float = 0.5) -> bool:
    if is_tesseract_available() or is_winrt_ocr_available():
        return True
    url, model = get_ocr_config()
    if not _is_local_port_open(url, timeout_s=min(timeout_s, 0.08)):
        return False
    try:
        import httpx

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
    return False


_SPEAKER_LINE_RE = re.compile(
    r"^(?!\d{1,2}:\d{2}\b)(?=[A-Za-zÀ-ỹ0-9_.\- ]*[A-Za-zÀ-ỹ])[A-Za-zÀ-ỹ0-9_.\- ]{1,24}\s*:\s*\S"
)
_MOBILE_META_LINE_RE = re.compile(
    r"^(?:[0-9oOuU]{1,2}[:•.]?[0-9oOuU]{2,3}\s*)?(?:[·•.\-]\s*)?(?:(?:đã|da|dä|đä|oa|oä|0a|dã)\s+)?(?:xem|gửi|gui|nhận|nhan|seen|sent|delivered)\s*$|"
    r"^(?:\d{1,2}|[Il1][t1]):?\d{2}\s*$",
    re.IGNORECASE,
)
_INLINE_READ_RECEIPT_RE = re.compile(
    r"\s+(?:[0-9oOuU]{1,2}[:•.]?[0-9oOuU]{2,3}\s+)?(?:[·•]\s*)?(?:(?:đã|da|dä|đä|oa|oä|0a)\s*)?(?:xem|em|gem|yern|gửi|gui|nhận|nhan|seen|sent|delivered)\s*$|"
    r"\s+\d{1,2}[:•.]?\d{2}\s*[.·•]?\s*(?:đã|da|dä|đä|di|dĩ)\s*$|"
    r"\s+\d{2}\s+\d{2}\s+(?:DO|DA|OA|DX)\s*$|"
    r"\s+\d{1,2}\s*[.•:]{2,}[a-z]{1,4}\s*$|"
    r"\s*[·•]\s*(?:yern|xem|em|gem|[a-z]\.[·•][a-z]{1,4})?\s*$",
    re.IGNORECASE,
)
_RECALLED_MSG_LINE_RE = re.compile(
    r"^(?:tin\s*nh[aăâắằẳẵặ]n\s*[dđ][aãa]\s*(?:\S{1,8}c|bi|bị)\s*thu\s*h[oôồổỗộ]i|"
    r"message\s+unsent|this\s+message\s+was\s+deleted)\s*$",
    re.IGNORECASE,
)
_INLINE_RECALLED_MSG_RE = re.compile(
    r"\s+(?:tin\s*nh[aăâắằẳẵặ]n\s*[dđ][aãa]\s*(?:\S{1,8}c|bi|bị)\s*thu\s*h[oôồổỗộ]i|"
    r"message\s+unsent|this\s+message\s+was\s+deleted)\s*$",
    re.IGNORECASE,
)
_STICKER_LINE_RE = re.compile(
    r"^[^\wÀ-ỹ]{0,4}\[(?:sticker|gif|emoji|ảnh|anh|hình\s*ảnh|hinh\s*anh)\].*$",
    re.IGNORECASE,
)
_INPUT_BAR_LINE_RE = re.compile(
    r"^(?:nh[aậ]p\s+tin\s+nh[aắ]n|g[oõ]\s+tin\s+nh[aắ]n|so[aạ]n\s+tin\s+nh[aắ]n|type\s+a\s+message|message\.\.\.).*$|"
    r"^(?:g[uử]i|gti|send)\s*$",
    re.IGNORECASE,
)
_INLINE_INPUT_BAR_RE = re.compile(
    r"\s+(?:nh[aậ]p\s+tin\s+nh[aắ]n|g[oõ]\s+tin\s+nh[aắ]n|type\s+a\s+message)(?:\.{0,3}\s*(?:g[uử]i|gti|send)?)?\s*$",
    re.IGNORECASE,
)
_TRAILING_REACTION_ARTIFACT_RE = re.compile(r"(?<=[.!?])\s+[a-z]\s*$")
_DATE_DIVIDER_LINE_RE = re.compile(
    r"^(?:\d{1,3}\s+tin\s+nh[aắ]n\s+m[oớ]i|h[oô]m\s+nay|h[oô]m\s+qua|ch[uư]a\s+[dđ][oọ]c|unread\s+messages|today|yesterday|"
    r"th[uứ]\s+\w+,\s*\d{1,2}/\d{1,2}(?:/\d{2,4})?)"
    r"(?:\s*[·•\-]\s*(?:ch[uư]a\s+[dđ][oọ]c|unread|h[oô]m\s+nay|today|yesterday))?\s*$",
    re.IGNORECASE,
)
_REACTION_PILL_LINE_RE = re.compile(r"^[\W_a-zA-Z]{0,2}\s*\d{1,2}\s*$")
_STATUS_BAR_LINE_RE = re.compile(
    r"^\d{1,2}:\d{2}\s+(?:5g|4g|lte|wi-?fi|\d{1,3}%|[A-Za-zÀ-ỹ0-9\s%]{1,36})$",
    re.IGNORECASE,
)
_NON_VN_OCR_DIACRITIC_TABLE = str.maketrans(
    {
        "ä": "a",
        "å": "a",
        "Ä": "A",
        "Å": "A",
        "ö": "o",
        "Ö": "O",
        "ü": "u",
        "Ü": "U",
        "ë": "e",
        "Ë": "E",
        "ï": "i",
        "Ï": "I",
        "ñ": "n",
        "Ñ": "N",
    }
)
_OCR_GLITCH_REPLACEMENTS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b0k\b", re.IGNORECASE), "Ok"),
    (re.compile(r"\bnh6m\b", re.IGNORECASE), "nhóm"),
    (re.compile(r"\bd6i\b", re.IGNORECASE), "đổi"),
    (
        re.compile(
            r"\bddi\s+(?=sang\b|qua\b|wa\b|về\b|ve\b|quán\b|quan\b|địa\b|dia\b|phòng\b|phong\b|chỗ\b|cho\b|venue\b|lịch\b|lich\b|buổi\b|buoi\b|budi\b|giờ\b|gio\b|gid\b)",
            re.IGNORECASE,
        ),
        "đổi ",
    ),
    (re.compile(r"\bdia\s+di[eé]m\b", re.IGNORECASE), "địa điểm"),
    (re.compile(r"\bddi\s+(?=budi\b|buoi\b|buổi\b|họp\b|hop\b)", re.IGNORECASE), "dời "),
    (re.compile(r"\b(?:ch[oóố]t\s+)?[Il1]di\s+(?:l[aạ]i\s+)?(?=\d)", re.IGNORECASE), "chốt lùi lại "),
    (re.compile(r"\b[Il1]di\s+l[aạ]i\b", re.IGNORECASE), "lùi lại"),
    (re.compile(r"\btr[duưe][dđeo]c\b", re.IGNORECASE), "trước"),
    (re.compile(r"(?<=\d\s)ph[eé]t\b", re.IGNORECASE), "phút"),
    (re.compile(r"\bngddi\b", re.IGNORECASE), "người"),
    (re.compile(r"\bVddn\b"), "Vườn"),
    (re.compile(r"\bdddng\b", re.IGNORECASE), "đường"),
    (re.compile(r"\b(?:5G|4G|SG|LTE)\s+\d{1,3}%\s*", re.IGNORECASE), ""),
    (re.compile(r"\bM[dđ][il1]\b"), "Mới"),
    (re.compile(r"\bD[dđ][il1](?=\s+(?:sang|qua|v[eề])\b)", re.IGNORECASE), "dời"),
    (re.compile(r"(?<!\d)(1\d|2[0-3]|0?[6-9])1-4([0-5]\d)(?!\d)"), r"\1h\2"),
    (re.compile(r"\b(ti[eéế]ng|gi[oờ])\s+vi\s+(?=\d{1,2}\s*(?:ph[uú]t|p\b))", re.IGNORECASE), r"\1 và "),
    (re.compile(r"\bbudi\b", re.IGNORECASE), "buổi"),
    (re.compile(r"\brdi\s+nha\b", re.IGNORECASE), "rời nhà"),
    (re.compile(r"\bPhdng\b", re.IGNORECASE), "Phòng"),
    (re.compile(r"\bGi6\b"), "Gió"),
    (re.compile(r"\bMdi\b"), "Mới"),
    (re.compile(r"\bCdn\b"), "Còn"),
    (re.compile(r"\bIcy\s+thuat\b", re.IGNORECASE), "kỹ thuật"),
    (re.compile(r"\btei\s+(?=Ph[oò]ng\b|Qu[aá]n\b|Ti[eệ]m\b|S[aả]nh\b)", re.IGNORECASE), "tại "),
    (re.compile(r"\b(?:gid|giU)\s+(?=\d{1,2}\s*(?:h|g|:))", re.IGNORECASE), "giữ "),
    (re.compile(r"(?<![A-Za-z0-9])IS([hg])([0-5]\d)(?!\d)", re.IGNORECASE), r"18\1\2"),
    (re.compile(r"(?<![A-Za-z0-9])I(\d)([hg])([0-5]\d)(?!\d)", re.IGNORECASE), r"1\1\2\3"),
    (
        re.compile(
            r"(\b(?:sang|qua|l[uú]c|ch[oóố]t|th[aà]nh|v[eề])\s+)(1[0-9]|2[0-3]|0?[6-9])9([0-5]\d)(?!\d)",
            re.IGNORECASE,
        ),
        r"\1\2g\3",
    ),
    (re.compile(r"(\d{1,2})\s+h\s*(\d{2})\b", re.IGNORECASE), r"\1h\2"),
    (re.compile(r"(\d{1,2})\s*gid\b", re.IGNORECASE), r"\1 giờ"),
    (
        re.compile(
            r"\b(m[oộ]t|hai|ba|b[oố]n|t[uư]|n[aă]m|s[aá]u|b[aảẩ]y|t[aá]m|ch[ií]n|m[uư][oờ]i(?:\s+m[oộ]t|\s+hai)?)\s+gid\b",
            re.IGNORECASE,
        ),
        r"\1 giờ",
    ),
    (re.compile(r"\bgiff\s+(?=\d{1,2}\s*(?:h|g|:))", re.IGNORECASE), "giữ "),
    (
        re.compile(r"\b(ph[uú]t|ti[eéế]ng|gi[oờ])\s+vdi\s+(?=\d{1,2}\s*(?:ph[uú]t|p\b))", re.IGNORECASE),
        r"\1 với ",
    ),
    (re.compile(r"(?<!\d)(1[0-9]|2[0-3]|0?[6-9])b\b"), r"\1h"),
    (re.compile(r"\bch[oóố]t\s+luan\b", re.IGNORECASE), "chốt luôn"),
    (re.compile(r"\bmpi\s+ng[uư][dđ][il1]\b", re.IGNORECASE), "mọi người"),
    (re.compile(r"\bth[il1]f\b(?=\s+(?:hai|ba|t[uư]|n[aă]m|s[aá]u|b[aả]y|[2-7])\b)", re.IGNORECASE), "thứ"),
    (re.compile(r"\bl[il1]{2}\s+(?=\d)", re.IGNORECASE), "lùi "),
    (re.compile(r"\bdl-rgc\b", re.IGNORECASE), "được"),
    (re.compile(r"\b(đổi|doi|dời|giữ|giu)\s+gid\b", re.IGNORECASE), r"\1 giờ"),
    (re.compile(r"\bnUa\b"), "nữa"),
    (re.compile(r"\bch6t\b", re.IGNORECASE), "chốt"),
    (re.compile(r"\bchdt\b", re.IGNORECASE), "chốt"),
    (re.compile(r"\bh6p\b", re.IGNORECASE), "họp"),
    (re.compile(r"\bt6i\b", re.IGNORECASE), "tối"),
    (re.compile(r"\bth[\(\[\{][fr]\b(?=\s+(?:hai|ba|t[uư]|n[aă]m|s[aá]u|b[aả]y|[2-7])\b)", re.IGNORECASE), "thứ"),
    (re.compile(r"\bthém\b", re.IGNORECASE), "thêm"),
    (re.compile(r"\btiéng\b", re.IGNORECASE), "tiếng"),
    (re.compile(r"\b[Gg]iU\b"), "giữ"),
    (re.compile(r"\b(?:[Il1]di|l[uù]i)\s+l[ae][ij]\b", re.IGNORECASE), "lùi lại"),
    (re.compile(r"\bn[eưử]a\s+ti[eéế]ng\b", re.IGNORECASE), "nửa tiếng"),
    (re.compile(r"\bnhdng\b", re.IGNORECASE), "nhưng"),
    (re.compile(r"\bchuyén\b", re.IGNORECASE), "chuyển"),
    (re.compile(r"\btrén\b", re.IGNORECASE), "trên"),
    (re.compile(r"\bbdt\b", re.IGNORECASE), "bớt"),
    (re.compile(r"\b([12])\s+[Il]h\b"), r"\g<1>1h"),
    (re.compile(r"\bTra\s+[Il1]di\b", re.IGNORECASE), "Trả lời"),
    (
        re.compile(
            r"(\d{1,2}\s*(?:h|g|:)\s*\d{0,2}(?:\s*(?:am|pm))?)\s+[d0]\s+(?=qu[aá]n\b|ph[oò]ng\b|ti[eệ]m\b|nh[aà]\s*h[aà]ng\b|t[oò]a\b|s[aả]nh\b|h[eẻ]m\b|\d+\s+[A-ZÀ-Ỹ])",
            re.IGNORECASE,
        ),
        r"\1 ở ",
    ),
    (re.compile(r"\bb[eé]\s+k[eé]o\b", re.IGNORECASE), "bể kèo"),
    (re.compile(r"\bh[il1u][yý]\s+k[eé]o\b", re.IGNORECASE), "hủy kèo"),
    (re.compile(r"\bH[eéèẽẹ]m(?=\s+\d)", re.IGNORECASE), "Hẻm"),
    (re.compile(r"\bb[Cct][ft]a\s+m[oôố]t\b", re.IGNORECASE), "bữa mốt"),
    (re.compile(r"\bddi\s+xu[6oô]ng\b", re.IGNORECASE), "dời xuống"),
    (re.compile(r"(?<=\d\s)r[du][dđ][il1]\b", re.IGNORECASE), "rưỡi"),
    (re.compile(r"\b(gi[oờ]|ti[eéế]ng)\s+r[du][dđ][il1]\b", re.IGNORECASE), r"\1 rưỡi"),
    (re.compile(r"\bchiéu\b(?=\s|$|[.,!?])", re.IGNORECASE), "chiều"),
    (re.compile(r"\bT\s+TTM\b"), "TTTM"),
    (re.compile(r"\bd[eéè]\s+xem\b", re.IGNORECASE), "để xem"),
    (re.compile(r"\bch[uư][ftdđ]a\s+(?=ch[oóố]t\b|ch[aăắ]c\b|r[oõ]\b|th[oôố]ng\b)", re.IGNORECASE), "chưa "),
    (re.compile(r"\bgiao\s+di[eé]n\b", re.IGNORECASE), "giao diện"),
    (
        re.compile(
            r"\bthc['’]?[r!](?=\s+(?:Hai|Ba|Tu|Tư|Nam|Năm|Sau|Sáu|Bay|Bảy|[2-7])\b)",
            re.IGNORECASE,
        ),
        "thứ",
    ),
    (re.compile(r"\bB[eé]p\b"), "Bếp"),
    (re.compile(r"(?<=\bBếp\s)X(?:da|tra|cfa)\b"), "Xưa"),
    (
        re.compile(
            r"\bg[il1]d(?=\s+(?:s[aá]ng|tr[uư]a|chi[eề]u|t[oố]i|l[aà]m|k[eé]m|r[uư][oỡ]i)\b)",
            re.IGNORECASE,
        ),
        "giờ",
    ),
    (re.compile(r"\btrc\s*\(\s*dc\b", re.IGNORECASE), "trước"),
    (re.compile(r"\b[lI]h(\d{1,2}p?)\b"), r"1h\1"),
    (re.compile(r"\btrvc\s+ti[eéế]p\b", re.IGNORECASE), "trực tiếp"),
    (re.compile(r"\b(trực\s+tiếp)\s+d\s+(?=Ph[oò]ng\b|Qu[aá]n\b)", re.IGNORECASE), r"\1 ở "),
    (re.compile(r"\bl[il1]{2}\s+l[ae][ij]\b", re.IGNORECASE), "lùi lại"),
    (re.compile(r"\bsdm(?=\s+(?:l[eéê]n|h[oơd]n|\d))", re.IGNORECASE), "sớm"),
    (re.compile(r"\blén(?=\s+(?:\d|s[oớ]m|sdm))", re.IGNORECASE), "lên"),
    (re.compile(r"\b(sớm)\s+hdn\b", re.IGNORECASE), r"\1 hơn"),
    (re.compile(r"\bddi\s+l[eéê]n\b", re.IGNORECASE), "dời lên"),
    (re.compile(r"\b(?:11|ll|h)6m(?=\s+(?:tr[uư][oớ]c|sau|nay)\b)", re.IGNORECASE), "hôm"),
    (re.compile(r"\b(\d{1,2}\s*(?:h|g|giờ|gio)?)\s+rudi\b", re.IGNORECASE), r"\1 rưỡi"),
    (
        re.compile(
            r"\b(\d{1,2}(?:h|g|:)\d{0,2}|\d{1,2}\s*(?:giờ|gio|rưỡi|ruoi))\s+tdi(?=\s+\d)",
            re.IGNORECASE,
        ),
        r"\1 tới",
    ),
    (re.compile(r"\bdén(?=\s+\d)", re.IGNORECASE), "đến"),
    (re.compile(r"\bgi\s+d6\b", re.IGNORECASE), "gì đó"),
    (re.compile(r"\b(Bếp|Tre)\s+Viet\b"), r"\1 Việt"),
]


def _normalize_latin_ocr_glitches(text: str) -> str:
    out = text.translate(_NON_VN_OCR_DIACRITIC_TABLE)
    for pat, repl in _OCR_GLITCH_REPLACEMENTS:
        out = pat.sub(repl, out)
    return out


def _clean_ocr_text(raw: str) -> str:
    cleaned = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
    cleaned = re.sub(r"^```[a-zA-Z]*\n?", "", cleaned)
    cleaned = re.sub(r"\n?```$", "", cleaned)
    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    return "\n".join(lines)


def _merge_wrapped_chat_lines(lines: list[str], *, strip_mobile_chrome: bool = True) -> str:
    """Filter mobile status-bar/read-receipt/date-divider/reaction chrome and re-join wrapped bubbles."""
    filtered: list[str] = []
    has_speaker_lines = any(_SPEAKER_LINE_RE.match(ln.strip()) for ln in lines)
    seen_first_speaker = False

    for raw in lines:
        line = raw.strip().translate(_NON_VN_OCR_DIACRITIC_TABLE)
        if not line:
            continue
        if strip_mobile_chrome:
            line = _INLINE_READ_RECEIPT_RE.sub("", line).strip()
            line = _TRAILING_REACTION_ARTIFACT_RE.sub("", line).strip()
            if not line:
                continue
            if _MOBILE_META_LINE_RE.match(line):
                continue
            if _DATE_DIVIDER_LINE_RE.match(line):
                continue
            if _REACTION_PILL_LINE_RE.match(line):
                continue
            if _STICKER_LINE_RE.match(line):
                continue
            if _INPUT_BAR_LINE_RE.match(line):
                continue
            if _RECALLED_MSG_LINE_RE.match(line):
                continue
            line = _INLINE_RECALLED_MSG_RE.sub("", _INLINE_INPUT_BAR_RE.sub("", line)).strip()
            if not line:
                continue
            if has_speaker_lines and not seen_first_speaker:
                if _SPEAKER_LINE_RE.match(line):
                    seen_first_speaker = True
                elif (
                    _STATUS_BAR_LINE_RE.match(line)
                    or re.match(r"^(?:forwarded\s+from|chuyển\s+tiếp\s+từ)\b", line, re.IGNORECASE)
                    or len(line.split()) <= 8
                ):
                    # Skip top phone status bar & chat room title header before first speaker turn
                    continue
        if not filtered or _SPEAKER_LINE_RE.match(line):
            filtered.append(line)
        else:
            filtered[-1] = f"{filtered[-1]} {line}"

    if strip_mobile_chrome:
        filtered = [
            _TRAILING_REACTION_ARTIFACT_RE.sub(
                "",
                _INLINE_RECALLED_MSG_RE.sub(
                    "", _INLINE_INPUT_BAR_RE.sub("", _INLINE_READ_RECEIPT_RE.sub("", ln))
                ),
            ).strip()
            for ln in filtered
        ]
        filtered = [ln for ln in filtered if ln]

    joined = "\n".join(filtered)
    return _normalize_latin_ocr_glitches(joined)


def _fold_ocr_line(line: str) -> str:
    nfkd = unicodedata.normalize("NFKD", line.replace("đ", "d").replace("Đ", "D"))
    folded = "".join(ch for ch in nfkd if unicodedata.category(ch) != "Mn").lower()
    return re.sub(r"[^a-z0-9:]+", " ", folded).strip()


def _lines_similar(a: str, b: str, threshold: float = 0.72) -> bool:
    fa = _fold_ocr_line(a)
    fb = _fold_ocr_line(b)
    if not fa or not fb:
        return fa == fb
    if fa == fb:
        return True
    return SequenceMatcher(None, fa, fb).ratio() >= threshold


def stitch_ocr_transcripts(parts: list[str]) -> tuple[str, int]:
    """Merge ordered multi-screenshot transcripts while deduplicating overlapping boundary lines."""
    merged: list[str] = []
    deduped = 0

    for part in parts:
        lines = [ln.strip() for ln in part.splitlines() if ln.strip()]
        if not lines:
            continue
        if not merged:
            merged.extend(lines)
            continue

        # Find the longest suffix of `merged` matching a prefix of `lines`
        max_k = min(6, len(merged), len(lines))
        overlap = 0
        for k in range(max_k, 0, -1):
            if all(_lines_similar(merged[-k + i], lines[i]) for i in range(k)):
                overlap = k
                break

        if overlap > 0:
            deduped += overlap
            merged.extend(lines[overlap:])
        else:
            # Guard against a single repeated boundary line with a leading status artifact
            skip = 0
            while skip < len(lines) and merged and _lines_similar(merged[-1], lines[skip]):
                skip += 1
                deduped += 1
            merged.extend(lines[skip:])

    return "\n".join(merged), deduped


def extract_chat_with_tesseract_ocr(
    image_bytes: bytes,
    timeout_s: float = 15.0,
) -> OcrExtractResult:
    """Cross-platform local Tesseract OCR (`vie+eng` when Vietnamese traineddata is installed)."""
    binary = find_tesseract_executable()
    if not binary:
        return OcrExtractResult(
            ok=False,
            model="tesseract_local",
            error=(
                "Chưa tìm thấy Tesseract OCR cục bộ trên máy. "
                "Hãy cài Tesseract kèm gói ngôn ngữ tiếng Việt (`vie`), dùng Ollama Vision cục bộ, "
                "hoặc dán hội thoại thủ công."
            ),
        )

    langs = get_tesseract_languages(binary)
    if "vie" in langs and "eng" in langs:
        lang_arg = "vie+eng"
        lang_warning: str | None = None
    elif "vie" in langs:
        lang_arg = "vie"
        lang_warning = None
    else:
        lang_arg = "eng"
        lang_warning = (
            "Tesseract cục bộ chưa có gói ngôn ngữ tiếng Việt (`vie`), đang dùng `eng` — "
            "hãy kiểm tra nhanh dấu tiếng Việt trước khi phân tích."
        )

    ext = _detect_ext(image_bytes)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tf:
            tf.write(image_bytes)
            tmp_path = Path(tf.name)
        proc = subprocess.run(
            [binary, str(tmp_path), "stdout", "-l", lang_arg, "--psm", "6"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            check=False,
        )
    except Exception:
        return OcrExtractResult(
            ok=False,
            model=f"tesseract:{lang_arg}",
            error="Không thể chạy Tesseract OCR cục bộ trên ảnh này.",
        )
    finally:
        if tmp_path is not None:
            with suppress(Exception):
                tmp_path.unlink(missing_ok=True)

    if proc.returncode != 0:
        return OcrExtractResult(
            ok=False,
            model=f"tesseract:{lang_arg}",
            error="Tesseract OCR không trả về văn bản hợp lệ cho ảnh này.",
        )

    raw_lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    text = _merge_wrapped_chat_lines(raw_lines)
    if not text:
        return OcrExtractResult(
            ok=False,
            model=f"tesseract:{lang_arg}",
            error="Tesseract OCR không đọc được dòng hội thoại nào từ ảnh chụp.",
        )
    warnings = [
        f"Đã trích xuất hội thoại bằng Tesseract OCR cục bộ ({lang_arg}). Vui lòng kiểm tra trước khi phân tích."
    ]
    if lang_warning:
        warnings.append(lang_warning)
    return OcrExtractResult(
        ok=True,
        chat_text=text,
        model=f"tesseract:{lang_arg}",
        warnings=warnings,
    )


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
    import httpx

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
    - engine='auto': Tier 1 Ollama Vision (127.0.0.1) -> Tier 2 local Tesseract (vie+eng) -> Tier 3 Windows WinRT OCR.
    - engine='ollama': local Ollama Vision only.
    - engine='tesseract': local Tesseract OCR CLI only (with clear fallback message if absent).
    - engine='winrt': zero-download offline Windows WinRT OCR only.
    """
    valid, reason = validate_image_bytes(image_bytes)
    url, model = get_ocr_config()
    if not valid:
        return OcrExtractResult(ok=False, model=model, error=reason)

    if engine == "tesseract":
        return extract_chat_with_tesseract_ocr(image_bytes)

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

    # Tier 2: Cross-platform local Tesseract (vie+eng) fallback in 'auto' mode
    if engine == "auto" and is_tesseract_available():
        tess_res = extract_chat_with_tesseract_ocr(image_bytes)
        if tess_res.ok:
            if not ollama_reachable:
                tess_res.warnings.insert(
                    0,
                    f"Ollama ({model} trên 127.0.0.1:11434) chưa chạy; đã tự động chuyển sang Tesseract OCR cục bộ.",
                )
            return tess_res

    # Tier 3: Zero-download offline Windows WinRT fallback in 'auto' mode
    if engine == "auto" and is_winrt_ocr_available():
        winrt_res = extract_chat_with_winrt_ocr(image_bytes)
        if winrt_res.ok:
            if not ollama_reachable:
                winrt_res.warnings.insert(
                    0,
                    f"Ollama ({model} trên 127.0.0.1:11434) và Tesseract chưa sẵn sàng; đã tự động chuyển sang Windows OCR cục bộ.",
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
                f"Không thể kết nối OCR cục bộ ({model} trên 127.0.0.1:11434) và chưa cài Tesseract (`vie+eng`). "
                "Hãy chạy 'ollama serve', cài Tesseract cục bộ, hoặc dán văn bản chat thủ công."
            ),
        )
    return OcrExtractResult(
        ok=False,
        model=model,
        error="Không đọc được dòng hội thoại nào từ ảnh chụp. Vui lòng thử ảnh rõ nét hơn hoặc dán chữ thủ công.",
    )


def extract_chat_from_images(
    images: list[bytes],
    *,
    engine: str = "auto",
    timeout_s: float = 25.0,
) -> OcrExtractResult:
    """Transcribe multiple ordered chat screenshots locally and stitch overlapping lines."""
    if not images:
        return OcrExtractResult(
            ok=False,
            model=get_ocr_config()[1],
            error="Chưa chọn ảnh chụp hội thoại nào để đọc OCR.",
        )
    if len(images) > MAX_BATCH_IMAGES:
        return OcrExtractResult(
            ok=False,
            model=get_ocr_config()[1],
            error=f"Chỉ hỗ trợ ghép tối đa {MAX_BATCH_IMAGES} ảnh chụp mỗi lần để đảm bảo tốc độ xử lý cục bộ.",
        )

    if len(images) == 1:
        return extract_chat_from_image(images[0], engine=engine, timeout_s=timeout_s)

    parts: list[str] = []
    models_used: list[str] = []
    warnings: list[str] = []
    failed_indices: list[int] = []

    for idx, raw in enumerate(images, start=1):
        res = extract_chat_from_image(raw, engine=engine, timeout_s=timeout_s)
        if res.ok and res.chat_text.strip():
            parts.append(res.chat_text)
            if res.model not in models_used:
                models_used.append(res.model)
        else:
            failed_indices.append(idx)

    if not parts:
        return OcrExtractResult(
            ok=False,
            model=models_used[0] if models_used else get_ocr_config()[1],
            error="Không đọc được văn bản từ bất kỳ ảnh chụp nào trong lô ảnh đã chọn.",
        )

    stitched, deduped = stitch_ocr_transcripts(parts)
    if failed_indices:
        warnings.append(
            f"Bỏ qua ảnh #{', #'.join(str(i) for i in failed_indices)} do không trích xuất được chữ."
        )
    summary = f"Đã ghép cục bộ {len(parts)}/{len(images)} ảnh chụp hội thoại"
    if deduped > 0:
        summary += f" (tự động loại bỏ {deduped} dòng chồng lặp ở phần nối ảnh)"
    summary += ". Vui lòng kiểm tra nhanh trước khi bấm Phân tích đề xuất."
    warnings.insert(0, summary)

    return OcrExtractResult(
        ok=True,
        chat_text=stitched,
        model="+".join(models_used),
        warnings=warnings,
    )
