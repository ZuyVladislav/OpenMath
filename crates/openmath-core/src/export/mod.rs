//! Layer 3a: Pure Rust vector GOST 2.104 PDF and native OMML DOCX exporters (0% Python).

pub mod docx_gost;
pub mod pdf_gost;

pub use docx_gost::export_gost_docx_bytes;
pub use pdf_gost::export_gost_pdf_bytes;
