"""Cryptographic protection for OpenMath collapsible Areas (Protect Area).

Implements authenticated encryption using AES-256-GCM with keys derived via
PBKDF2-HMAC-SHA256 (200,000 iterations by default, 128-bit random salt,
96-bit random nonce, and area_id bound as Additional Authenticated Data).
"""

from __future__ import annotations

import base64
import copy
import json
import os
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from openmath.models import Region, Worksheet

DEFAULT_KDF_ITERATIONS = 200_000
MIN_KDF_ITERATIONS = 10_000
_SALT_BYTES = 16
_NONCE_BYTES = 12
_KEY_BYTES = 32  # AES-256


class AreaDecryptionError(ValueError):
    """Raised when an Area password is wrong or encrypted payload fails GCM authentication."""


def _derive_key(password: str, salt: bytes, iterations: int) -> bytes:
    if not password:
        raise ValueError("Password must not be empty.")
    iters = max(MIN_KDF_ITERATIONS, int(iterations))
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=_KEY_BYTES,
        salt=salt,
        iterations=iters,
    )
    return kdf.derive(password.encode("utf-8"))


def encrypt_area_regions(
    regions: list[Region],
    password: str,
    area_id: str,
    *,
    iterations: int = DEFAULT_KDF_ITERATIONS,
) -> tuple[str, str, int]:
    """Encrypt a list of child `Region` objects with AES-256-GCM + PBKDF2-HMAC-SHA256.

    Returns `(payload_b64, salt_b64, iterations)` where `payload_b64` encodes `nonce || ciphertext+tag`.
    """
    if not password:
        raise ValueError("Password must not be empty.")
    salt = os.urandom(_SALT_BYTES)
    nonce = os.urandom(_NONCE_BYTES)
    key = _derive_key(password, salt, iterations)
    aesgcm = AESGCM(key)
    plaintext = json.dumps(
        [r.model_dump(mode="json") for r in regions],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    aad = f"openmath:area:v1:{area_id}".encode("utf-8")
    ct = aesgcm.encrypt(nonce, plaintext, aad)
    payload_b64 = base64.b64encode(nonce + ct).decode("ascii")
    salt_b64 = base64.b64encode(salt).decode("ascii")
    return payload_b64, salt_b64, max(MIN_KDF_ITERATIONS, int(iterations))


def decrypt_area_regions(
    payload_b64: str,
    salt_b64: str,
    iterations: int,
    password: str,
    area_id: str,
) -> list[Region]:
    """Decrypt and authenticate an encrypted Area payload back into `Region` models."""
    if not password:
        raise AreaDecryptionError("Password is required to unlock a protected area.")
    try:
        raw = base64.b64decode(payload_b64.encode("ascii"), validate=True)
        salt = base64.b64decode(salt_b64.encode("ascii"), validate=True)
    except Exception as exc:
        raise AreaDecryptionError("Corrupted encrypted area payload.") from exc
    if len(raw) <= _NONCE_BYTES + 16:
        raise AreaDecryptionError("Encrypted area payload is truncated.")
    nonce = raw[:_NONCE_BYTES]
    ct = raw[_NONCE_BYTES:]
    key = _derive_key(password, salt, iterations)
    aesgcm = AESGCM(key)
    aad = f"openmath:area:v1:{area_id}".encode("utf-8")
    try:
        plaintext = aesgcm.decrypt(nonce, ct, aad)
    except InvalidTag as exc:
        raise AreaDecryptionError("Invalid password or tampered protected area.") from exc
    except Exception as exc:
        raise AreaDecryptionError("Failed to decrypt protected area.") from exc

    try:
        items: list[dict[str, Any]] = json.loads(plaintext.decode("utf-8"))
        return [Region.model_validate(item) for item in items]
    except Exception as exc:
        raise AreaDecryptionError("Decrypted area content is invalid.") from exc


def _area_child_ids(worksheet: Worksheet, area: Region) -> set[str]:
    """Return IDs of regions geometrically enclosed inside `area`'s vertical band on the same page."""
    y_start = float(area.y)
    y_end = y_start + max(10.0, float(area.area_height_mm or 70.0))
    child_ids: set[str] = set()
    for r in worksheet.regions:
        if r.id == area.id or r.kind == "area":
            continue
        if r.page == area.page and y_start < float(r.y) <= y_end:
            child_ids.add(r.id)
    return child_ids


def lock_worksheet_area(
    worksheet: Worksheet,
    area_id: str,
    password: str,
    *,
    hide_on_export: bool = True,
    iterations: int = DEFAULT_KDF_ITERATIONS,
) -> Worksheet:
    """Protect an `area` region with AES-256-GCM, encrypting and removing its enclosed child regions."""
    ws = copy.deepcopy(worksheet)
    area = next((r for r in ws.regions if r.id == area_id and r.kind == "area"), None)
    if area is None:
        raise KeyError(f"Area region '{area_id}' not found.")
    if area.area_locked:
        raise ValueError(f"Area region '{area_id}' is already locked.")

    child_ids = _area_child_ids(ws, area)
    children = [r for r in ws.regions if r.id in child_ids]
    payload_b64, salt_b64, iters = encrypt_area_regions(
        children,
        password=password,
        area_id=area.id,
        iterations=iterations,
    )
    ws.regions = [r for r in ws.regions if r.id not in child_ids]
    area.area_locked = True
    area.area_collapsed = True
    area.area_hide_on_export = bool(hide_on_export)
    area.area_encrypted_payload = payload_b64
    area.area_kdf_salt = salt_b64
    area.area_kdf_iterations = iters
    area.area_protected_count = len(children)
    return ws


def unlock_worksheet_area(
    worksheet: Worksheet,
    area_id: str,
    password: str,
) -> Worksheet:
    """Verify password and transactionally decrypt a protected `area`, restoring all enclosed child regions.

    Never drops child regions on ID collisions and only clears ciphertext metadata after
    all decrypted children are verified and committed to the cloned worksheet.
    """
    ws = copy.deepcopy(worksheet)
    area = next((r for r in ws.regions if r.id == area_id and r.kind == "area"), None)
    if area is None:
        raise KeyError(f"Area region '{area_id}' not found.")
    if not area.area_locked:
        return ws
    if not area.area_encrypted_payload or not area.area_kdf_salt:
        raise AreaDecryptionError(
            "This protected area was imported from an external encrypted Mathcad confidentialArea "
            "and does not contain an OpenMath AES-256-GCM payload."
        )

    children = decrypt_area_regions(
        area.area_encrypted_payload,
        area.area_kdf_salt,
        area.area_kdf_iterations or DEFAULT_KDF_ITERATIONS,
        password=password,
        area_id=area.id,
    )
    expected_count = int(area.area_protected_count or 0)
    if expected_count > 0 and len(children) != expected_count:
        raise AreaDecryptionError(
            f"Protected area integrity mismatch: expected {expected_count} regions, decrypted {len(children)}."
        )

    existing_ids = {r.id for r in ws.regions}
    restored: list[Region] = []
    for ch in children:
        ch_copy = copy.deepcopy(ch)
        if ch_copy.id in existing_ids:
            base_id = ch_copy.id
            suffix = 1
            cand = f"{base_id}_restored"
            while cand in existing_ids:
                suffix += 1
                cand = f"{base_id}_restored_{suffix}"
            ch_copy.id = cand
        existing_ids.add(ch_copy.id)
        restored.append(ch_copy)

    if len(restored) != len(children):
        raise AreaDecryptionError("Transactional area unlock failed to stage all child regions.")

    ws.regions.extend(restored)
    area.area_locked = False
    area.area_collapsed = False
    area.area_encrypted_payload = ""
    area.area_kdf_salt = ""
    area.area_protected_count = 0
    return ws
