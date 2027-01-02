//! Layer 1: Pure Rust `.mcdx` (Mathcad Prime ZIP/OPC) and `.xmcd` (Mathcad 12-15 XML)
//! reader, writer, and AES-256-GCM `Protect Area` encryption.

pub mod crypto;
pub mod reader;
pub mod writer;
pub mod xmcd;

pub use crypto::{
    AreaCryptoError, DEFAULT_KDF_ITERATIONS, decrypt_area_regions, encrypt_area_regions,
    lock_worksheet_area, unlock_worksheet_area,
};
pub use reader::{McdxError, McdxLimits, McdxReadReport, read_mcdx_bytes, read_mcdx_with_report};
pub use writer::write_mcdx_bytes;
pub use xmcd::read_xmcd_str;
