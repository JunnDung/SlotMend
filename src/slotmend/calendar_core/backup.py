"""Authenticated AES-256-GCM local backup & corruption-proof atomic restore (.smbak)."""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import os
import struct
from datetime import UTC, datetime
from typing import Any

MAGIC = b"SMBK"
FORMAT_VERSION = 1
SCHEMA_VERSION = 1
DEFAULT_KDF_ITERATIONS = 600_000
MIN_PASSPHRASE_LENGTH = 8
MAX_HEADER_BYTES = 8192
MAX_DECOMPRESSED_BYTES = 50 * 1024 * 1024  # 50 MiB zip-bomb guard


class BackupError(ValueError):
    """Base error for encrypted backup/restore failures."""


class BackupAuthError(BackupError):
    """Raised on wrong passphrase or tampered ciphertext/header/tag."""


class BackupFormatError(BackupError):
    """Raised on corrupted, truncated, or unsupported .smbak files."""


def _derive_key(passphrase: str, salt: bytes, iterations: int) -> bytes:
    return hashlib.pbkdf2_hmac(
        "sha256",
        passphrase.encode("utf-8"),
        salt,
        iterations,
        dklen=32,
    )


def _canonical_json_bytes(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def encrypt_backup_payload(
    state_data: dict[str, Any],
    passphrase: str,
    *,
    iterations: int = DEFAULT_KDF_ITERATIONS,
) -> bytes:
    """Encrypt a full local SlotMend state snapshot into an authenticated .smbak binary container."""
    if not passphrase or len(passphrase) < MIN_PASSPHRASE_LENGTH:
        raise BackupError(
            f"Mật khẩu sao lưu phải dài tối thiểu {MIN_PASSPHRASE_LENGTH} ký tự."
        )
    if iterations < 10_000:
        raise BackupError("Số vòng lặp KDF không đạt mức tối thiểu an toàn.")

    data_bytes = _canonical_json_bytes(state_data)
    data_sha256 = hashlib.sha256(data_bytes).hexdigest()
    envelope = {
        "schema_version": SCHEMA_VERSION,
        "sha256_data": data_sha256,
        "data": state_data,
    }
    compressed = gzip.compress(_canonical_json_bytes(envelope), compresslevel=6)

    salt = os.urandom(16)
    nonce = os.urandom(12)
    key = _derive_key(passphrase, salt, iterations)

    header = {
        "format_version": FORMAT_VERSION,
        "kdf": "pbkdf2_sha256",
        "iterations": iterations,
        "cipher": "aes-256-gcm",
        "salt_b64": base64.b64encode(salt).decode("ascii"),
        "nonce_b64": base64.b64encode(nonce).decode("ascii"),
        "created_at": datetime.now(UTC).isoformat(),
    }
    header_bytes = _canonical_json_bytes(header)
    prefix = MAGIC + struct.pack(">I", len(header_bytes)) + header_bytes

    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    aesgcm = AESGCM(key)
    ciphertext = aesgcm.encrypt(nonce, compressed, associated_data=prefix)
    return prefix + ciphertext


def decrypt_backup_payload(raw_bytes: bytes, passphrase: str) -> dict[str, Any]:
    """Verify AAD + GCM tag, decompress, verify SHA-256 checksum, and return state_data."""
    if not raw_bytes or len(raw_bytes) < 8 + 16:
        raise BackupFormatError("Tệp sao lưu quá ngắn hoặc bị cắt cụt.")
    if raw_bytes[:4] != MAGIC:
        raise BackupFormatError("Định dạng tệp sao lưu không hợp lệ (sai chữ ký SMBK).")

    (header_len,) = struct.unpack(">I", raw_bytes[4:8])
    if header_len <= 0 or header_len > MAX_HEADER_BYTES or 8 + header_len + 16 > len(raw_bytes):
        raise BackupFormatError("Phần đầu tệp sao lưu bị hỏng hoặc không hợp lệ.")

    header_bytes = raw_bytes[8 : 8 + header_len]
    prefix = raw_bytes[: 8 + header_len]
    ciphertext = raw_bytes[8 + header_len :]

    try:
        header = json.loads(header_bytes.decode("utf-8"))
    except Exception as exc:
        raise BackupFormatError("Không đọc được siêu dữ liệu tệp sao lưu.") from exc

    if not isinstance(header, dict):
        raise BackupFormatError("Siêu dữ liệu sao lưu không hợp lệ.")
    if header.get("format_version") != FORMAT_VERSION:
        raise BackupFormatError(
            f"Phiên bản sao lưu không được hỗ trợ: {header.get('format_version')}."
        )
    if header.get("cipher") != "aes-256-gcm" or header.get("kdf") != "pbkdf2_sha256":
        raise BackupFormatError("Thuật toán mã hóa sao lưu không được hỗ trợ.")

    try:
        iterations = int(header["iterations"])
        salt = base64.b64decode(str(header["salt_b64"]), validate=True)
        nonce = base64.b64decode(str(header["nonce_b64"]), validate=True)
    except Exception as exc:
        raise BackupFormatError("Tham số mã hóa (salt/nonce/iterations) không hợp lệ.") from exc

    if iterations < 10_000 or iterations > 5_000_000 or len(salt) != 16 or len(nonce) != 12:
        raise BackupFormatError("Tham số mã hóa vượt ngưỡng an toàn.")

    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    key = _derive_key(passphrase, salt, iterations)
    aesgcm = AESGCM(key)
    try:
        compressed = aesgcm.decrypt(nonce, ciphertext, associated_data=prefix)
    except InvalidTag as exc:
        raise BackupAuthError(
            "Mật khẩu sao lưu không đúng hoặc tệp sao lưu đã bị sửa đổi/hỏng."
        ) from exc

    try:
        raw_json = gzip.decompress(compressed)
    except Exception as exc:
        raise BackupFormatError("Không thể giải nén dữ liệu sao lưu.") from exc
    if len(raw_json) > MAX_DECOMPRESSED_BYTES:
        raise BackupFormatError("Kích thước dữ liệu giải nén vượt giới hạn an toàn.")

    try:
        envelope = json.loads(raw_json.decode("utf-8"))
    except Exception as exc:
        raise BackupFormatError("Nội dung JSON bên trong bản sao lưu bị hỏng.") from exc

    if not isinstance(envelope, dict) or envelope.get("schema_version") != SCHEMA_VERSION:
        raise BackupFormatError("Phiên bản lược đồ sao lưu không tương thích.")

    data = envelope.get("data")
    if not isinstance(data, dict):
        raise BackupFormatError("Thiếu khối dữ liệu sao lưu.")

    actual_sha = hashlib.sha256(_canonical_json_bytes(data)).hexdigest()
    if actual_sha != envelope.get("sha256_data"):
        raise BackupFormatError("Kiểm tra toàn vẹn SHA-256 thất bại; dữ liệu đã bị hỏng.")

    for required_key in ("events", "revisions", "applied_fingerprints", "caldav_links"):
        if required_key not in data or not isinstance(data[required_key], list):
            raise BackupFormatError(f"Thiếu bảng dữ liệu bắt buộc '{required_key}' trong bản sao lưu.")

    return data
