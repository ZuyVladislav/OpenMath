//! Cryptographic protection for OpenMath collapsible Areas (`Protect Area`).
//!
//! Wire-compatible with `openmath/area_crypto.py`:
//! - Cipher: AES-256-GCM (96-bit random nonce, 128-bit tag)
//! - KDF: PBKDF2-HMAC-SHA256 (`200_000` iterations default, 128-bit random salt)
//! - AAD: `openmath:area:v1:{area_id}`
//! - Payload: `base64(nonce || ciphertext || tag)`

use std::collections::HashSet;

use aes_gcm::{
    Aes256Gcm, Key, Nonce,
    aead::{Aead, KeyInit, Payload},
};
use base64::{Engine as _, engine::general_purpose::STANDARD as B64};
use pbkdf2::pbkdf2_hmac;
use sha2::Sha256;
use thiserror::Error;

use crate::model::{Region, WorksheetDoc};

pub const DEFAULT_KDF_ITERATIONS: u32 = 200_000;
pub const MIN_KDF_ITERATIONS: u32 = 10_000;
const SALT_BYTES: usize = 16;
const NONCE_BYTES: usize = 12;
const KEY_BYTES: usize = 32;

#[derive(Debug, Error)]
pub enum AreaCryptoError {
    #[error("Password must not be empty")]
    EmptyPassword,
    #[error("Area region '{0}' not found")]
    AreaNotFound(String),
    #[error("Area region '{0}' is already locked")]
    AlreadyLocked(String),
    #[error("Corrupted or invalid encrypted area payload: {0}")]
    InvalidPayload(String),
    #[error("Invalid password or tampered protected area")]
    DecryptionFailed,
    #[error("Random generator failure: {0}")]
    RngError(String),
}

fn derive_key(password: &str, salt: &[u8], iterations: u32) -> Result<[u8; KEY_BYTES], AreaCryptoError> {
    if password.is_empty() {
        return Err(AreaCryptoError::EmptyPassword);
    }
    let iters = iterations.max(MIN_KDF_ITERATIONS);
    let mut key = [0_u8; KEY_BYTES];
    pbkdf2_hmac::<Sha256>(password.as_bytes(), salt, iters, &mut key);
    Ok(key)
}

/// Encrypt child `Region`s using AES-256-GCM bound to `area_id` via AAD.
/// Returns `(payload_b64, salt_b64, effective_iterations)`.
pub fn encrypt_area_regions(
    regions: &[Region],
    password: &str,
    area_id: &str,
    iterations: u32,
) -> Result<(String, String, u32), AreaCryptoError> {
    if password.is_empty() {
        return Err(AreaCryptoError::EmptyPassword);
    }
    let mut salt = [0_u8; SALT_BYTES];
    let mut nonce_bytes = [0_u8; NONCE_BYTES];
    getrandom::getrandom(&mut salt).map_err(|e| AreaCryptoError::RngError(e.to_string()))?;
    getrandom::getrandom(&mut nonce_bytes).map_err(|e| AreaCryptoError::RngError(e.to_string()))?;

    let eff_iters = iterations.max(MIN_KDF_ITERATIONS);
    let key_bytes = derive_key(password, &salt, eff_iters)?;
    let key = Key::<Aes256Gcm>::from_slice(&key_bytes);
    let cipher = Aes256Gcm::new(key);
    let nonce = Nonce::from_slice(&nonce_bytes);

    let plaintext = serde_json::to_vec(regions)
        .map_err(|e| AreaCryptoError::InvalidPayload(e.to_string()))?;
    let aad = format!("openmath:area:v1:{area_id}");
    let ciphertext = cipher
        .encrypt(
            nonce,
            Payload {
                msg: &plaintext,
                aad: aad.as_bytes(),
            },
        )
        .map_err(|_| AreaCryptoError::DecryptionFailed)?;

    let mut combined = Vec::with_capacity(NONCE_BYTES + ciphertext.len());
    combined.extend_from_slice(&nonce_bytes);
    combined.extend_from_slice(&ciphertext);

    Ok((B64.encode(combined), B64.encode(salt), eff_iters))
}

/// Decrypt and authenticate a protected area payload back into child `Region`s.
pub fn decrypt_area_regions(
    payload_b64: &str,
    salt_b64: &str,
    iterations: u32,
    password: &str,
    area_id: &str,
) -> Result<Vec<Region>, AreaCryptoError> {
    if password.is_empty() {
        return Err(AreaCryptoError::EmptyPassword);
    }
    let raw = B64
        .decode(payload_b64.trim())
        .map_err(|e| AreaCryptoError::InvalidPayload(e.to_string()))?;
    let salt = B64
        .decode(salt_b64.trim())
        .map_err(|e| AreaCryptoError::InvalidPayload(e.to_string()))?;

    if raw.len() <= NONCE_BYTES + 16 {
        return Err(AreaCryptoError::InvalidPayload(
            "Encrypted area payload is truncated".to_owned(),
        ));
    }
    let (nonce_bytes, ct) = raw.split_at(NONCE_BYTES);
    let key_bytes = derive_key(password, &salt, iterations)?;
    let key = Key::<Aes256Gcm>::from_slice(&key_bytes);
    let cipher = Aes256Gcm::new(key);
    let nonce = Nonce::from_slice(nonce_bytes);
    let aad = format!("openmath:area:v1:{area_id}");

    let plaintext = cipher
        .decrypt(
            nonce,
            Payload {
                msg: ct,
                aad: aad.as_bytes(),
            },
        )
        .map_err(|_| AreaCryptoError::DecryptionFailed)?;

    serde_json::from_slice::<Vec<Region>>(&plaintext)
        .map_err(|e| AreaCryptoError::InvalidPayload(e.to_string()))
}

fn area_child_ids(ws: &WorksheetDoc, area: &Region) -> HashSet<String> {
    let y_start = area.y;
    let y_end = y_start + area.area_height_mm.max(10.0);
    ws.regions
        .iter()
        .filter(|r| r.id != area.id && r.kind != "area" && r.page == area.page && r.y > y_start && r.y <= y_end)
        .map(|r| r.id.clone())
        .collect()
}

/// Protect an `area` region with AES-256-GCM, encrypting and removing its enclosed child regions.
pub fn lock_worksheet_area(
    worksheet: &WorksheetDoc,
    area_id: &str,
    password: &str,
    hide_on_export: bool,
    iterations: u32,
) -> Result<WorksheetDoc, AreaCryptoError> {
    let mut ws = worksheet.clone();
    let area_idx = ws
        .regions
        .iter()
        .position(|r| r.id == area_id && r.kind == "area")
        .ok_or_else(|| AreaCryptoError::AreaNotFound(area_id.to_owned()))?;
    if ws.regions[area_idx].area_locked {
        return Err(AreaCryptoError::AlreadyLocked(area_id.to_owned()));
    }

    let child_ids = area_child_ids(&ws, &ws.regions[area_idx]);
    let children: Vec<Region> = ws
        .regions
        .iter()
        .filter(|r| child_ids.contains(&r.id))
        .cloned()
        .collect();

    let (payload_b64, salt_b64, eff_iters) =
        encrypt_area_regions(&children, password, area_id, iterations)?;

    ws.regions.retain(|r| !child_ids.contains(&r.id));
    if let Some(area) = ws.regions.iter_mut().find(|r| r.id == area_id && r.kind == "area") {
        area.area_locked = true;
        area.area_collapsed = true;
        area.area_hide_on_export = hide_on_export;
        area.area_encrypted_payload = payload_b64;
        area.area_kdf_salt = salt_b64;
        area.area_kdf_iterations = eff_iters;
        area.area_protected_count = children.len();
    }
    Ok(ws)
}

/// Verify password and transactionally decrypt a protected `area`, restoring all enclosed child regions.
pub fn unlock_worksheet_area(
    worksheet: &WorksheetDoc,
    area_id: &str,
    password: &str,
) -> Result<WorksheetDoc, AreaCryptoError> {
    let mut ws = worksheet.clone();
    let area_idx = ws
        .regions
        .iter()
        .position(|r| r.id == area_id && r.kind == "area")
        .ok_or_else(|| AreaCryptoError::AreaNotFound(area_id.to_owned()))?;
    if !ws.regions[area_idx].area_locked {
        return Ok(ws);
    }

    let area_snap = ws.regions[area_idx].clone();
    if area_snap.area_encrypted_payload.is_empty() || area_snap.area_kdf_salt.is_empty() {
        return Err(AreaCryptoError::InvalidPayload(
            "Protected area does not contain an OpenMath AES-256-GCM payload".to_owned(),
        ));
    }

    let iters = if area_snap.area_kdf_iterations == 0 {
        DEFAULT_KDF_ITERATIONS
    } else {
        area_snap.area_kdf_iterations
    };
    let children = decrypt_area_regions(
        &area_snap.area_encrypted_payload,
        &area_snap.area_kdf_salt,
        iters,
        password,
        &area_snap.id,
    )?;

    if area_snap.area_protected_count > 0 && children.len() != area_snap.area_protected_count {
        return Err(AreaCryptoError::InvalidPayload(format!(
            "Protected area integrity mismatch: expected {}, decrypted {}",
            area_snap.area_protected_count,
            children.len()
        )));
    }

    let mut existing_ids: HashSet<String> = ws.regions.iter().map(|r| r.id.clone()).collect();
    let mut restored = Vec::with_capacity(children.len());
    for mut ch in children {
        if existing_ids.contains(&ch.id) {
            let base = ch.id.clone();
            let mut suffix = 1_usize;
            let mut cand = format!("{base}_restored");
            while existing_ids.contains(&cand) {
                suffix += 1;
                cand = format!("{base}_restored_{suffix}");
            }
            ch.id = cand;
        }
        existing_ids.insert(ch.id.clone());
        restored.push(ch);
    }

    ws.regions.extend(restored);
    if let Some(area) = ws.regions.iter_mut().find(|r| r.id == area_id && r.kind == "area") {
        area.area_locked = false;
        area.area_collapsed = false;
        area.area_encrypted_payload.clear();
        area.area_kdf_salt.clear();
        area.area_protected_count = 0;
    }
    Ok(ws)
}
