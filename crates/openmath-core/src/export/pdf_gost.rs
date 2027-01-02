//! Pure Rust vector PDF 1.4 generator with authentic GOST 2.104-2006 frames
//! (Form 2 on sheet 1, Form 2a on subsequent sheets), formula/result tables,
//! Design Checks summary, and embedded vector Type 3 Cyrillic/Greek font with `/ToUnicode` CMap.
//!
//! Zero Python, zero ReportLab, zero external font files — runs identically on native & WASM.

use std::collections::BTreeMap;
use std::fmt::Write as _;

use crate::engine::checks::extract_design_checks;
use crate::model::{GostStamp, WorksheetDoc};

const MM_TO_PT: f64 = 72.0 / 25.4;

fn mm(v: f64) -> f64 {
    v * MM_TO_PT
}

/// Vector stroke description of a glyph in a 0..600 x 0..700 Type 3 coordinate grid.
/// Each polyline is a sequence of `(x, y)` points connected by `m` / `l`.
fn gost_glyph_strokes(ch: char) -> Vec<Vec<(i32, i32)>> {
    match ch {
        // Cyrillic uppercase (subset + full Russian alphabet)
        'А' => vec![vec![(50, 0), (260, 700), (470, 0)], vec![(120, 230), (400, 230)]],
        'Б' => vec![
            vec![(450, 700), (80, 700), (80, 0), (380, 0), (450, 90), (450, 290), (380, 380), (80, 380)],
        ],
        'В' => vec![
            vec![(80, 0), (80, 700), (360, 700), (430, 620), (430, 440), (350, 370), (80, 370)],
            vec![(350, 370), (450, 290), (450, 90), (370, 0), (80, 0)],
        ],
        'Г' => vec![vec![(90, 0), (90, 700), (450, 700)]],
        'Д' => vec![
            vec![(40, -100), (40, 0), (480, 0), (480, -100)],
            vec![(90, 0), (150, 700), (410, 700), (410, 0)],
        ],
        'Е' => vec![
            vec![(440, 700), (90, 700), (90, 0), (440, 0)],
            vec![(90, 370), (370, 370)],
        ],
        'Ё' => vec![
            vec![(440, 700), (90, 700), (90, 0), (440, 0)],
            vec![(90, 370), (370, 370)],
            vec![(170, 780), (170, 820)],
            vec![(350, 780), (350, 820)],
        ],
        'Ж' => vec![
            vec![(260, 0), (260, 700)],
            vec![(60, 700), (260, 350), (460, 700)],
            vec![(60, 0), (260, 350), (460, 0)],
        ],
        'З' => vec![
            vec![(80, 610), (160, 700), (370, 700), (440, 610), (440, 460), (350, 370), (200, 370)],
            vec![(350, 370), (450, 280), (450, 100), (370, 0), (150, 0), (70, 100)],
        ],
        'И' => vec![vec![(80, 700), (80, 0), (440, 700), (440, 0)]],
        'Й' => vec![
            vec![(80, 700), (80, 0), (440, 700), (440, 0)],
            vec![(180, 810), (260, 760), (340, 810)],
        ],
        'К' => vec![
            vec![(90, 0), (90, 700)],
            vec![(440, 700), (90, 330), (450, 0)],
        ],
        'Л' => vec![vec![(60, 0), (130, 180), (210, 700), (440, 700), (440, 0)]],
        'М' => vec![vec![(60, 0), (60, 700), (260, 240), (460, 700), (460, 0)]],
        'Н' => vec![
            vec![(80, 0), (80, 700)],
            vec![(440, 0), (440, 700)],
            vec![(80, 360), (440, 360)],
        ],
        'О' => vec![vec![
            (160, 700), (360, 700), (450, 580), (450, 120), (360, 0), (160, 0), (70, 120), (70, 580), (160, 700),
        ]],
        'П' => vec![vec![(80, 0), (80, 700), (440, 700), (440, 0)]],
        'Р' => vec![vec![(90, 0), (90, 700), (370, 700), (450, 610), (450, 420), (370, 330), (90, 330)]],
        'С' => vec![vec![(440, 590), (360, 700), (160, 700), (80, 580), (80, 120), (160, 0), (360, 0), (440, 110)]],
        'Т' => vec![vec![(50, 700), (470, 700)], vec![(260, 700), (260, 0)]],
        'У' => vec![vec![(70, 700), (260, 310), (450, 700)], vec![(260, 310), (150, 0), (70, 0)]],
        'Ф' => vec![
            vec![(260, 0), (260, 700)],
            vec![(140, 580), (380, 580), (460, 490), (460, 220), (380, 130), (140, 130), (60, 220), (60, 490), (140, 580)],
        ],
        'Х' => vec![vec![(70, 700), (450, 0)], vec![(450, 700), (70, 0)]],
        'Ц' => vec![
            vec![(80, 700), (80, 0), (420, 0), (420, 700)],
            vec![(420, 0), (480, 0), (480, -100)],
        ],
        'Ч' => vec![vec![(80, 700), (80, 400), (160, 330), (440, 330)], vec![(440, 700), (440, 0)]],
        'Ш' => vec![
            vec![(60, 700), (60, 0), (480, 0), (480, 700)],
            vec![(270, 700), (270, 0)],
        ],
        'Щ' => vec![
            vec![(60, 700), (60, 0), (460, 0), (460, 700)],
            vec![(260, 700), (260, 0)],
            vec![(460, 0), (520, 0), (520, -100)],
        ],
        'Ъ' => vec![
            vec![(40, 700), (160, 700), (160, 0), (390, 0), (460, 90), (460, 290), (390, 370), (160, 370)],
        ],
        'Ы' => vec![
            vec![(60, 700), (60, 0), (280, 0), (340, 80), (340, 280), (280, 360), (60, 360)],
            vec![(450, 700), (450, 0)],
        ],
        'Ь' => vec![vec![(90, 700), (90, 0), (370, 0), (440, 90), (440, 290), (370, 370), (90, 370)]],
        'Э' => vec![
            vec![(80, 590), (160, 700), (360, 700), (450, 580), (450, 120), (360, 0), (160, 0), (80, 110)],
            vec![(170, 360), (450, 360)],
        ],
        'Ю' => vec![
            vec![(60, 0), (60, 700)],
            vec![(60, 350), (200, 350)],
            vec![(270, 700), (410, 700), (480, 580), (480, 120), (410, 0), (270, 0), (200, 120), (200, 580), (270, 700)],
        ],
        'Я' => vec![
            vec![(440, 0), (440, 700), (170, 700), (90, 610), (90, 420), (170, 330), (440, 330)],
            vec![(240, 330), (80, 0)],
        ],

        // Cyrillic lowercase
        'а' => vec![
            vec![(100, 420), (180, 490), (350, 490), (420, 410), (420, 0)],
            vec![(420, 260), (160, 260), (90, 190), (90, 80), (160, 0), (350, 0), (420, 80)],
        ],
        'б' => vec![
            vec![(420, 680), (200, 640), (100, 520), (100, 100), (180, 0), (350, 0), (430, 100), (430, 340), (350, 440), (180, 440), (100, 340)],
        ],
        'в' => vec![
            vec![(100, 0), (100, 490), (330, 490), (400, 420), (400, 320), (330, 260), (100, 260)],
            vec![(330, 260), (420, 190), (420, 80), (340, 0), (100, 0)],
        ],
        'г' => vec![vec![(100, 0), (100, 490), (410, 490)]],
        'д' => vec![
            vec![(50, -90), (50, 0), (460, 0), (460, -90)],
            vec![(100, 0), (150, 490), (400, 490), (400, 0)],
        ],
        'е' => vec![
            vec![(90, 250), (420, 250), (420, 390), (340, 490), (170, 490), (90, 390), (90, 100), (170, 0), (390, 0)],
        ],
        'ё' => vec![
            vec![(90, 250), (420, 250), (420, 390), (340, 490), (170, 490), (90, 390), (90, 100), (170, 0), (390, 0)],
            vec![(170, 580), (170, 620)],
            vec![(340, 580), (340, 620)],
        ],
        'ж' => vec![
            vec![(260, 0), (260, 490)],
            vec![(70, 490), (260, 245), (450, 490)],
            vec![(70, 0), (260, 245), (450, 0)],
        ],
        'з' => vec![
            vec![(90, 420), (170, 490), (340, 490), (410, 420), (410, 320), (330, 260), (200, 260)],
            vec![(330, 260), (420, 190), (420, 80), (340, 0), (160, 0), (80, 80)],
        ],
        'и' => vec![vec![(90, 490), (90, 0), (420, 490), (420, 0)]],
        'й' => vec![
            vec![(90, 490), (90, 0), (420, 490), (420, 0)],
            vec![(180, 600), (255, 550), (330, 600)],
        ],
        'к' => vec![vec![(100, 0), (100, 490)], vec![(410, 490), (100, 230), (420, 0)]],
        'л' => vec![vec![(70, 0), (140, 140), (200, 490), (420, 490), (420, 0)]],
        'м' => vec![vec![(70, 0), (70, 490), (260, 180), (450, 490), (450, 0)]],
        'н' => vec![vec![(90, 0), (90, 490)], vec![(420, 0), (420, 490)], vec![(90, 250), (420, 250)]],
        'о' => vec![vec![
            (170, 490), (340, 490), (420, 390), (420, 100), (340, 0), (170, 0), (90, 100), (90, 390), (170, 490),
        ]],
        'п' => vec![vec![(90, 0), (90, 490), (420, 490), (420, 0)]],
        'р' => vec![
            vec![(100, -180), (100, 490), (350, 490), (430, 400), (430, 100), (350, 0), (100, 0)],
        ],
        'с' => vec![vec![(410, 400), (340, 490), (170, 490), (90, 390), (90, 100), (170, 0), (340, 0), (410, 90)]],
        'т' => vec![vec![(60, 490), (450, 490)], vec![(255, 490), (255, 0)]],
        'у' => vec![vec![(80, 490), (250, 120)], vec![(420, 490), (170, -180), (90, -180)]],
        'ф' => vec![
            vec![(260, -180), (260, 620)],
            vec![(150, 470), (370, 470), (440, 380), (440, 110), (370, 20), (150, 20), (80, 110), (80, 380), (150, 470)],
        ],
        'х' => vec![vec![(90, 490), (420, 0)], vec![(420, 490), (90, 0)]],
        'ц' => vec![
            vec![(90, 490), (90, 0), (410, 0), (410, 490)],
            vec![(410, 0), (470, 0), (470, -90)],
        ],
        'ч' => vec![vec![(90, 490), (90, 280), (160, 220), (420, 220)], vec![(420, 490), (420, 0)]],
        'ш' => vec![vec![(60, 490), (60, 0), (460, 0), (460, 490)], vec![(260, 490), (260, 0)]],
        'щ' => vec![
            vec![(60, 490), (60, 0), (450, 0), (450, 490)],
            vec![(255, 490), (255, 0)],
            vec![(450, 0), (510, 0), (510, -90)],
        ],
        'ъ' => vec![vec![(40, 490), (150, 490), (150, 0), (370, 0), (430, 80), (430, 220), (370, 280), (150, 280)]],
        'ы' => vec![
            vec![(70, 490), (70, 0), (270, 0), (330, 70), (330, 210), (270, 270), (70, 270)],
            vec![(440, 490), (440, 0)],
        ],
        'ь' => vec![vec![(100, 490), (100, 0), (350, 0), (420, 80), (420, 220), (350, 280), (100, 280)]],
        'э' => vec![
            vec![(90, 410), (160, 490), (340, 490), (420, 390), (420, 100), (340, 0), (160, 0), (90, 80)],
            vec![(180, 250), (420, 250)],
        ],
        'ю' => vec![
            vec![(60, 0), (60, 490)],
            vec![(60, 245), (190, 245)],
            vec![(260, 490), (390, 490), (460, 390), (460, 100), (390, 0), (260, 0), (190, 100), (190, 390), (260, 490)],
        ],
        'я' => vec![
            vec![(420, 0), (420, 490), (170, 490), (100, 410), (100, 290), (170, 220), (420, 220)],
            vec![(230, 220), (90, 0)],
        ],

        // Common Greek & engineering math symbols
        '№' => vec![
            vec![(40, 0), (40, 620), (310, 0), (310, 620)],
            vec![(380, 560), (480, 560), (480, 380), (380, 380), (380, 560)],
            vec![(370, 290), (490, 290)],
        ],
        'σ' => vec![
            vec![(480, 490), (200, 490), (90, 390), (90, 100), (180, 0), (340, 0), (420, 100), (420, 380), (340, 490)],
        ],
        'τ' => vec![vec![(80, 490), (450, 490)], vec![(260, 490), (260, 60), (330, 0)]],
        'π' => vec![vec![(60, 490), (460, 490)], vec![(170, 490), (170, 0)], vec![(360, 490), (360, 0)]],
        'μ' | 'µ' => vec![
            vec![(100, -160), (100, 490)],
            vec![(100, 100), (180, 0), (350, 0), (420, 100), (420, 490)],
            vec![(420, 100), (460, 0)],
        ],
        'Δ' => vec![vec![(60, 0), (260, 680), (460, 0), (60, 0)]],
        'Σ' => vec![vec![(450, 680), (70, 680), (290, 350), (70, 0), (450, 0)]],
        'Ω' => vec![
            vec![(70, 0), (190, 0), (110, 220), (110, 540), (200, 680), (320, 680), (410, 540), (410, 220), (330, 0), (450, 0)],
        ],
        'α' => vec![vec![(440, 470), (290, 80), (180, 0), (90, 90), (90, 380), (180, 470), (290, 380), (440, 0)]],
        'β' => vec![
            vec![(100, -160), (100, 620), (220, 700), (360, 700), (420, 600), (420, 440), (330, 360), (180, 360)],
            vec![(330, 360), (450, 280), (450, 90), (350, 0), (100, 0)],
        ],
        'γ' => vec![vec![(80, 490), (260, 100), (440, 490)], vec![(260, 100), (260, -160)]],
        'φ' | 'ϕ' => vec![
            vec![(260, -160), (260, 580)],
            vec![(160, 470), (360, 470), (440, 370), (440, 120), (360, 20), (160, 20), (80, 120), (80, 370), (160, 470)],
        ],
        '≤' => vec![vec![(430, 600), (90, 400), (430, 200)], vec![(90, 80), (430, 80)]],
        '≥' => vec![vec![(90, 600), (430, 400), (90, 200)], vec![(90, 80), (430, 80)]],
        '≠' => vec![vec![(80, 420), (440, 420)], vec![(80, 220), (440, 220)], vec![(380, 600), (140, 40)]],
        '±' => vec![vec![(260, 600), (260, 220)], vec![(90, 410), (430, 410)], vec![(90, 110), (430, 110)]],
        '°' => vec![vec![(190, 680), (330, 680), (370, 600), (330, 520), (190, 520), (150, 600), (190, 680)]],
        '—' | '–' => vec![vec![(60, 320), (460, 320)]],
        _ => vec![vec![(100, 100), (420, 100), (420, 550), (100, 550), (100, 100)]],
    }
}

/// Manages dynamically assigned byte codes (`1..=254`) for non-ASCII characters in our Type 3 font.
struct Type3Registry {
    char_to_code: BTreeMap<char, u8>,
    code_to_char: Vec<(u8, char)>,
}

impl Type3Registry {
    fn new() -> Self {
        Self {
            char_to_code: BTreeMap::new(),
            code_to_char: Vec::new(),
        }
    }

    fn code_for(&mut self, ch: char) -> Option<u8> {
        if let Some(&c) = self.char_to_code.get(&ch) {
            return Some(c);
        }
        let next_code = self.code_to_char.len() + 1;
        if next_code >= 254 {
            return None;
        }
        let code = next_code as u8;
        self.char_to_code.insert(ch, code);
        self.code_to_char.push((code, ch));
        Some(code)
    }
}

struct PdfPageCanvas {
    stream: String,
    page_w: f64,
    page_h: f64,
}

impl PdfPageCanvas {
    fn new(page_w: f64, page_h: f64) -> Self {
        Self {
            stream: String::with_capacity(8192),
            page_w,
            page_h,
        }
    }

    fn set_line_width(&mut self, w_mm: f64) {
        let _ = writeln!(self.stream, "{:.3} w", mm(w_mm));
    }

    fn set_stroke_gray(&mut self, g: f64) {
        let _ = writeln!(self.stream, "{:.3} G", g);
    }

    fn set_fill_gray(&mut self, g: f64) {
        let _ = writeln!(self.stream, "{:.3} g", g);
    }

    fn rect(&mut self, x_mm: f64, y_mm: f64, w_mm: f64, h_mm: f64) {
        let _ = writeln!(
            self.stream,
            "{:.2} {:.2} {:.2} {:.2} re S",
            mm(x_mm),
            mm(y_mm),
            mm(w_mm),
            mm(h_mm)
        );
    }

    fn line(&mut self, x1_mm: f64, y1_mm: f64, x2_mm: f64, y2_mm: f64) {
        let _ = writeln!(
            self.stream,
            "{:.2} {:.2} m {:.2} {:.2} l S",
            mm(x1_mm),
            mm(y1_mm),
            mm(x2_mm),
            mm(y2_mm)
        );
    }

    /// Draw UTF-8 text (mixing native `/F1` Helvetica for ASCII and `/F2` vector Type 3 for Cyrillic/Greek).
    fn draw_text(
        &mut self,
        x_mm: f64,
        y_mm: f64,
        size_pt: f64,
        bold: bool,
        text: &str,
        t3: &mut Type3Registry,
    ) {
        let ascii_font = if bold { "/F1B" } else { "/F1" };
        let _ = writeln!(self.stream, "BT");
        let _ = writeln!(self.stream, "{:.2} {:.2} Td", mm(x_mm), mm(y_mm));

        let mut cur_is_t3: Option<bool> = None;
        let mut buf_ascii = String::new();
        let mut buf_t3: Vec<u8> = Vec::new();

        let flush_ascii = |stream: &mut String, buf: &mut String| {
            if buf.is_empty() {
                return;
            }
            let _ = writeln!(stream, "({buf}) Tj");
            buf.clear();
        };
        let flush_t3 = |stream: &mut String, buf: &mut Vec<u8>| {
            if buf.is_empty() {
                return;
            }
            stream.push('<');
            for b in buf.iter() {
                let _ = write!(stream, "{b:02X}");
            }
            stream.push_str("> Tj\n");
            buf.clear();
        };

        for ch in text.chars() {
            if ch.is_ascii() && (ch as u32) >= 32 && (ch as u32) <= 126 {
                if cur_is_t3 != Some(false) {
                    flush_t3(&mut self.stream, &mut buf_t3);
                    let _ = writeln!(self.stream, "{ascii_font} {:.2} Tf", size_pt);
                    cur_is_t3 = Some(false);
                }
                match ch {
                    '(' => buf_ascii.push_str("\\("),
                    ')' => buf_ascii.push_str("\\)"),
                    '\\' => buf_ascii.push_str("\\\\"),
                    other => buf_ascii.push(other),
                }
            } else if let Some(code) = t3.code_for(ch) {
                if cur_is_t3 != Some(true) {
                    flush_ascii(&mut self.stream, &mut buf_ascii);
                    let _ = writeln!(self.stream, "/F2 {:.2} Tf", size_pt);
                    cur_is_t3 = Some(true);
                }
                buf_t3.push(code);
            }
        }
        flush_ascii(&mut self.stream, &mut buf_ascii);
        flush_t3(&mut self.stream, &mut buf_t3);
        let _ = writeln!(self.stream, "ET");
    }

    /// Draw authentic GOST 2.104-2006 frame & title block:
    /// Form 2 (55 mm) on page 1, Form 2a (15 mm) on page >= 2.
    fn draw_gost_frame(
        &mut self,
        stamp: &GostStamp,
        page_num: usize,
        total_pages: usize,
        t3: &mut Type3Registry,
    ) {
        let left = 20.0;
        let right = 5.0;
        let top = 5.0;
        let bottom = 5.0;
        let w_mm = self.page_w / MM_TO_PT;
        let h_mm = self.page_h / MM_TO_PT;
        let tb_w = w_mm - left - right;

        self.set_stroke_gray(0.0);
        self.set_fill_gray(0.0);

        // Outer GOST border (0.7 mm)
        self.set_line_width(0.7);
        self.rect(left, bottom, tb_w, h_mm - top - bottom);

        let doc_code = if stamp.document_code.trim().is_empty() {
            "ОМ-001"
        } else {
            stamp.document_code.trim()
        };
        let doc_title = if stamp.title.trim().is_empty() {
            "Инженерный расчет"
        } else {
            stamp.title.trim()
        };
        let org = stamp.organization.trim();
        let author = stamp.author.trim();
        let checker = stamp.checker.trim();

        if page_num <= 1 {
            // GOST 2.104-2006 Form 2 (height 55 mm)
            let tb_h = 55.0;
            self.set_line_width(0.5);
            self.rect(left, bottom, tb_w, tb_h);

            let left_cols = [7.0, 10.0, 23.0, 15.0, 10.0]; // total 65 mm
            let x_left_end = left + 65.0;
            let x_right_blk = w_mm - right - 50.0;
            let y_code_bot = bottom + 40.0;

            self.line(x_left_end, bottom, x_left_end, bottom + tb_h);
            self.line(x_left_end, y_code_bot, w_mm - right, y_code_bot);
            self.line(x_right_blk, bottom, x_right_blk, y_code_bot);

            // Left signature grid (11 rows x 5 mm)
            self.set_line_width(0.25);
            let mut cx = left;
            for (idx, &cw) in left_cols[..left_cols.len() - 1].iter().enumerate() {
                cx += cw;
                let y_start = if idx == 0 { bottom + 30.0 } else { bottom };
                self.line(cx, y_start, cx, bottom + tb_h);
            }
            for r in 1..11 {
                let ry = bottom + (r as f64) * 5.0;
                self.set_line_width(if r == 6 || r == 7 { 0.45 } else { 0.22 });
                self.line(left, ry, x_left_end, ry);
            }

            // Right block: Lit (15) | Sheet (15) | Sheets (20) over Organization (25 mm)
            let y_lit_hdr = bottom + 35.0;
            let y_org_top = bottom + 25.0;
            self.set_line_width(0.45);
            self.line(x_right_blk, y_org_top, w_mm - right, y_org_top);
            self.set_line_width(0.25);
            self.line(x_right_blk, y_lit_hdr, w_mm - right, y_lit_hdr);
            self.line(x_right_blk + 15.0, y_org_top, x_right_blk + 15.0, y_code_bot);
            self.line(x_right_blk + 30.0, y_org_top, x_right_blk + 30.0, y_code_bot);

            // Labels inside Form 2
            self.draw_text(left + 1.0, bottom + 31.3, 6.2, false, "Изм.", t3);
            self.draw_text(left + 7.5, bottom + 31.3, 6.2, false, "Лист", t3);
            self.draw_text(left + 18.0, bottom + 31.3, 6.2, false, "№ докум.", t3);
            self.draw_text(left + 41.0, bottom + 31.3, 6.2, false, "Подп.", t3);
            self.draw_text(left + 56.0, bottom + 31.3, 6.2, false, "Дата", t3);

            self.draw_text(left + 1.2, bottom + 26.3, 6.5, false, "Разраб.", t3);
            self.draw_text(left + 1.2, bottom + 21.3, 6.5, false, "Пров.", t3);
            self.draw_text(left + 1.2, bottom + 6.3, 6.5, false, "Н. контр.", t3);
            self.draw_text(left + 1.2, bottom + 1.3, 6.5, false, "Утв.", t3);

            if !author.is_empty() {
                self.draw_text(left + 18.0, bottom + 26.3, 6.8, false, truncate_chars(author, 16), t3);
            }
            if !checker.is_empty() {
                self.draw_text(left + 18.0, bottom + 21.3, 6.8, false, truncate_chars(checker, 16), t3);
            }

            // Document code & title
            self.draw_text(x_left_end + 4.0, y_code_bot + 5.0, 11.0, true, truncate_chars(doc_code, 34), t3);
            self.draw_text(x_left_end + 4.0, bottom + 20.0, 10.0, true, truncate_chars(doc_title, 26), t3);

            // Right block headers & sheet numbers
            self.draw_text(x_right_blk + 3.0, y_lit_hdr + 1.3, 6.5, false, "Лит.", t3);
            self.draw_text(x_right_blk + 17.0, y_lit_hdr + 1.3, 6.5, false, "Лист", t3);
            self.draw_text(x_right_blk + 32.0, y_lit_hdr + 1.3, 6.5, false, "Листов", t3);
            self.draw_text(x_right_blk + 20.0, y_org_top + 3.5, 8.5, true, &page_num.to_string(), t3);
            self.draw_text(x_right_blk + 37.0, y_org_top + 3.5, 8.5, true, &total_pages.to_string(), t3);
            if !org.is_empty() {
                self.draw_text(x_right_blk + 3.0, bottom + 10.0, 7.5, false, truncate_chars(org, 22), t3);
            }
        } else {
            // GOST 2.104-2006 Form 2a (height 15 mm on subsequent sheets)
            let tb_h = 15.0;
            self.set_line_width(0.5);
            self.rect(left, bottom, tb_w, tb_h);

            let x_left_end = left + 65.0;
            let x_sheet = w_mm - right - 10.0;
            self.line(x_left_end, bottom, x_left_end, bottom + tb_h);
            self.line(x_sheet, bottom, x_sheet, bottom + tb_h);

            self.set_line_width(0.25);
            let mut cx = left;
            for &cw in &[7.0, 10.0, 23.0, 15.0] {
                cx += cw;
                self.line(cx, bottom, cx, bottom + tb_h);
            }
            self.line(left, bottom + 5.0, x_left_end, bottom + 5.0);
            self.line(left, bottom + 10.0, x_left_end, bottom + 10.0);
            self.line(x_sheet, bottom + 8.0, w_mm - right, bottom + 8.0);

            self.draw_text(left + 1.0, bottom + 1.3, 6.0, false, "Изм.", t3);
            self.draw_text(left + 7.5, bottom + 1.3, 6.0, false, "Лист", t3);
            self.draw_text(left + 18.0, bottom + 1.3, 6.0, false, "№ докум.", t3);
            self.draw_text(left + 41.0, bottom + 1.3, 6.0, false, "Подп.", t3);
            self.draw_text(left + 56.0, bottom + 1.3, 6.0, false, "Дата", t3);

            self.draw_text(x_left_end + 4.0, bottom + 5.2, 10.0, true, truncate_chars(doc_code, 38), t3);
            self.draw_text(x_sheet + 1.5, bottom + 9.5, 6.0, false, "Лист", t3);
            self.draw_text(x_sheet + 3.2, bottom + 2.2, 8.5, true, &page_num.to_string(), t3);
        }
    }
}

fn truncate_chars(s: &str, max_chars: usize) -> &str {
    match s.char_indices().nth(max_chars) {
        Some((idx, _)) => &s[..idx],
        None => s,
    }
}

/// Generate a standalone vector GOST 2.104-2006 PDF byte buffer for `doc`.
pub fn export_gost_pdf_bytes(doc: &WorksheetDoc) -> Vec<u8> {
    let w_mm = if doc.page_settings.width_mm > 50.0 {
        doc.page_settings.width_mm
    } else {
        210.0
    };
    let h_mm = if doc.page_settings.height_mm > 50.0 {
        doc.page_settings.height_mm
    } else {
        297.0
    };
    let page_w = mm(w_mm);
    let page_h = mm(h_mm);
    let use_gost = doc.page_settings.gost_frame || !doc.page_settings.gost_stamp.document_code.is_empty();
    let x_left = if use_gost { 25.0 } else { doc.page_settings.margin_left_mm.max(15.0) };
    let content_w = (w_mm - x_left - 10.0).max(120.0);

    let mut t3 = Type3Registry::new();
    let mut pages: Vec<PdfPageCanvas> = Vec::new();
    pages.push(PdfPageCanvas::new(page_w, page_h));
    let mut cur_y = h_mm - 16.0;

    let min_y_for_page = |page_num: usize| -> f64 {
        if use_gost {
            if page_num <= 1 { 67.0 } else { 27.0 }
        } else {
            18.0
        }
    };

    let ensure_space = |needed_mm: f64, pages: &mut Vec<PdfPageCanvas>, cur_y: &mut f64| {
        let pno = pages.len();
        if *cur_y - needed_mm < min_y_for_page(pno) {
            pages.push(PdfPageCanvas::new(page_w, page_h));
            *cur_y = h_mm - 16.0;
        }
    };

    // Document Title Header
    {
        let p = pages.last_mut().expect("at least one page");
        let title = if doc.title.trim().is_empty() {
            "Инженерный расчет OpenMath"
        } else {
            doc.title.trim()
        };
        p.draw_text(x_left, cur_y, 13.0, true, truncate_chars(title, 72), &mut t3);
        cur_y -= 6.5;
        if !doc.description.trim().is_empty() {
            p.draw_text(
                x_left,
                cur_y,
                8.5,
                false,
                truncate_chars(doc.description.trim(), 95),
                &mut t3,
            );
            cur_y -= 6.0;
        }
        p.set_line_width(0.35);
        p.line(x_left, cur_y + 2.0, x_left + content_w, cur_y + 2.0);
        cur_y -= 5.0;
    }

    // Calculation Results Table Header
    ensure_space(12.0, &mut pages, &mut cur_y);
    {
        let p = pages.last_mut().expect("page");
        p.draw_text(x_left, cur_y, 10.0, true, "1. Расчетные выражения и результаты", &mut t3);
        cur_y -= 6.0;
        p.set_line_width(0.3);
        p.rect(x_left, cur_y - 1.5, content_w, 6.0);
        p.line(x_left + 95.0, cur_y - 1.5, x_left + 95.0, cur_y + 4.5);
        p.line(x_left + 145.0, cur_y - 1.5, x_left + 145.0, cur_y + 4.5);
        p.draw_text(x_left + 2.0, cur_y, 8.2, true, "Выражение / формула", &mut t3);
        p.draw_text(x_left + 97.0, cur_y, 8.2, true, "Значение", &mut t3);
        p.draw_text(x_left + 147.0, cur_y, 8.2, true, "Ед. изм.", &mut t3);
        cur_y -= 6.0;
    }

    // Rows for each region in evaluation order
    for idx in doc.sorted_region_indices() {
        let r = &doc.regions[idx];
        if r.kind == "area" && r.area_hide_on_export {
            continue;
        }
        match r.kind.as_str() {
            "text" => {
                if r.text.trim().is_empty() {
                    continue;
                }
                ensure_space(7.0, &mut pages, &mut cur_y);
                let p = pages.last_mut().expect("page");
                let bold = matches!(r.text_style.as_str(), "title" | "heading");
                let sz = if bold { 9.5 } else { 8.2 };
                p.draw_text(x_left, cur_y, sz, bold, truncate_chars(r.text.trim(), 92), &mut t3);
                cur_y -= 5.8;
            }
            "math" | "program" | "solve" => {
                ensure_space(6.5, &mut pages, &mut cur_y);
                let p = pages.last_mut().expect("page");
                let expr_txt = if r.kind == "math" {
                    r.expression.trim().to_owned()
                } else if r.kind == "solve" {
                    format!("Solve({}): {}", r.solve_mode, r.constraints.join("; "))
                } else {
                    format!("Program {}", r.program_target)
                };
                let (val_txt, unit_txt) = match &r.result {
                    Some(res) if res.ok => (res.display_value.clone(), res.unit.clone()),
                    Some(res) => (
                        format!("ERR: {}", res.error.as_deref().unwrap_or("error")),
                        String::new(),
                    ),
                    None => ("-".to_owned(), r.result_unit.clone()),
                };
                p.set_line_width(0.2);
                p.rect(x_left, cur_y - 1.5, content_w, 5.8);
                p.line(x_left + 95.0, cur_y - 1.5, x_left + 95.0, cur_y + 4.3);
                p.line(x_left + 145.0, cur_y - 1.5, x_left + 145.0, cur_y + 4.3);
                p.draw_text(x_left + 1.8, cur_y, 7.8, false, truncate_chars(&expr_txt, 54), &mut t3);
                p.draw_text(x_left + 96.8, cur_y, 7.8, false, truncate_chars(&val_txt, 28), &mut t3);
                p.draw_text(x_left + 146.8, cur_y, 7.8, false, truncate_chars(&unit_txt, 14), &mut t3);
                cur_y -= 5.8;
            }
            _ => {}
        }
    }

    // Normative Design Checks section
    let report = extract_design_checks(doc);
    if report.total_checks > 0 {
        ensure_space(16.0, &mut pages, &mut cur_y);
        cur_y -= 3.0;
        {
            let p = pages.last_mut().expect("page");
            let hdr = format!(
                "2. Нормативный аудит Design Checks [{}] (Пройдено: {}/{})",
                if report.ok { "PASS" } else { "FAIL" },
                report.passed,
                report.total_checks
            );
            p.draw_text(x_left, cur_y, 10.0, true, &hdr, &mut t3);
            cur_y -= 6.0;
            p.set_line_width(0.3);
            p.rect(x_left, cur_y - 1.5, content_w, 5.8);
            p.line(x_left + 45.0, cur_y - 1.5, x_left + 45.0, cur_y + 4.3);
            p.line(x_left + 72.0, cur_y - 1.5, x_left + 72.0, cur_y + 4.3);
            p.draw_text(x_left + 1.8, cur_y, 8.0, true, "Параметр", &mut t3);
            p.draw_text(x_left + 46.8, cur_y, 8.0, true, "Статус", &mut t3);
            p.draw_text(x_left + 73.8, cur_y, 8.0, true, "Заключение", &mut t3);
            cur_y -= 5.8;
        }
        for ch in &report.checks {
            ensure_space(6.5, &mut pages, &mut cur_y);
            let p = pages.last_mut().expect("page");
            p.set_line_width(0.2);
            p.rect(x_left, cur_y - 1.5, content_w, 5.8);
            p.line(x_left + 45.0, cur_y - 1.5, x_left + 45.0, cur_y + 4.3);
            p.line(x_left + 72.0, cur_y - 1.5, x_left + 72.0, cur_y + 4.3);
            p.draw_text(x_left + 1.8, cur_y, 7.8, false, truncate_chars(&ch.label, 22), &mut t3);
            p.draw_text(x_left + 46.8, cur_y, 7.8, true, &ch.status, &mut t3);
            p.draw_text(x_left + 73.8, cur_y, 7.5, false, truncate_chars(&ch.message, 58), &mut t3);
            cur_y -= 5.8;
        }
    }

    // Stamp GOST 2.104 frames on all pages with final total page count
    let total_pages = pages.len();
    let mut stamp = doc.page_settings.gost_stamp.clone();
    if stamp.title.trim().is_empty() {
        stamp.title = doc.title.clone();
    }
    if stamp.author.trim().is_empty() {
        stamp.author = doc.author.clone();
    }
    if use_gost {
        for (i, page) in pages.iter_mut().enumerate() {
            page.draw_gost_frame(&stamp, i + 1, total_pages, &mut t3);
        }
    }

    assemble_pdf(&pages, page_w, page_h, &t3)
}

fn assemble_pdf(pages: &[PdfPageCanvas], page_w: f64, page_h: f64, t3: &Type3Registry) -> Vec<u8> {
    let mut objects: Vec<Vec<u8>> = Vec::new();
    let push_obj = |objs: &mut Vec<Vec<u8>>, body: Vec<u8>| -> usize {
        objs.push(body);
        objs.len() // 1-based PDF object number
    };

    // Reserve slots 1 (Catalog), 2 (Pages), 3 (F1 Helvetica), 4 (F1B Helvetica-Bold), 5 (F2 Type3)
    push_obj(&mut objects, Vec::new()); // 1
    push_obj(&mut objects, Vec::new()); // 2
    push_obj(
        &mut objects,
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>".to_vec(),
    ); // 3
    push_obj(
        &mut objects,
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>".to_vec(),
    ); // 4
    push_obj(&mut objects, Vec::new()); // 5 (Type 3 font filled below)

    // Build Type 3 CharProcs and ToUnicode CMap
    let mut char_procs = String::from("<<");
    let mut diffs = String::from("[1");
    let mut widths = String::from("[");
    let mut cmap = String::from(
        "/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n\
         /CIDSystemInfo << /Registry (OpenMath) /Ordering (GOST) /Supplement 0 >> def\n\
         /CMapName /OpenMathGOST def\n/CMapType 2 def\n\
         1 begincodespacerange\n<01> <FE>\nendcodespacerange\n",
    );
    if !t3.code_to_char.is_empty() {
        let _ = writeln!(cmap, "{} beginbfchar", t3.code_to_char.len());
    }

    for &(code, ch) in &t3.code_to_char {
        let gname = format!("g{code}");
        let mut gstream = String::from("540 0 0 -200 540 850 d1\n45 w 1 J 1 j\n");
        for poly in gost_glyph_strokes(ch) {
            if let Some(&(x0, y0)) = poly.first() {
                let _ = write!(gstream, "{x0} {y0} m ");
                for &(x, y) in &poly[1..] {
                    let _ = write!(gstream, "{x} {y} l ");
                }
                gstream.push_str("S\n");
            }
        }
        let gbytes = gstream.into_bytes();
        let mut obj = format!("<< /Length {} >>\nstream\n", gbytes.len()).into_bytes();
        obj.extend_from_slice(&gbytes);
        obj.extend_from_slice(b"\nendstream");
        let g_id = push_obj(&mut objects, obj);
        let _ = write!(char_procs, " /{gname} {g_id} 0 R");
        let _ = write!(diffs, " /{gname}");
        widths.push_str(" 540");
        let _ = writeln!(cmap, "<{code:02X}> <{:04X}>", ch as u32);
    }
    if !t3.code_to_char.is_empty() {
        cmap.push_str("endbfchar\n");
    }
    cmap.push_str("endcmap\nCMapName currentdict /CMap defineresource pop\nend\nend");
    char_procs.push_str(" >>");
    diffs.push(']');
    widths.push(']');

    let cmap_bytes = cmap.into_bytes();
    let mut cmap_obj = format!("<< /Length {} >>\nstream\n", cmap_bytes.len()).into_bytes();
    cmap_obj.extend_from_slice(&cmap_bytes);
    cmap_obj.extend_from_slice(b"\nendstream");
    let cmap_id = push_obj(&mut objects, cmap_obj);

    let last_char = t3.code_to_char.len().max(1);
    let t3_dict = if t3.code_to_char.is_empty() {
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
            .to_owned()
    } else {
        format!(
            "<< /Type /Font /Subtype /Type3 /FontBBox [0 -200 540 850] \
             /FontMatrix [0.001 0 0 0.001 0 0] \
             /CharProcs {char_procs} \
             /Encoding << /Type /Encoding /Differences {diffs} >> \
             /FirstChar 1 /LastChar {last_char} \
             /Widths {widths} \
             /ToUnicode {cmap_id} 0 R >>"
        )
    };
    objects[4] = t3_dict.into_bytes();

    // Build page objects and content streams
    let mut page_ids = Vec::with_capacity(pages.len());
    for page in pages {
        let sbytes = page.stream.as_bytes();
        let mut c_obj = format!("<< /Length {} >>\nstream\n", sbytes.len()).into_bytes();
        c_obj.extend_from_slice(sbytes);
        c_obj.extend_from_slice(b"\nendstream");
        let content_id = push_obj(&mut objects, c_obj);
        let p_dict = format!(
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {:.2} {:.2}] \
             /Resources << /Font << /F1 3 0 R /F1B 4 0 R /F2 5 0 R >> >> \
             /Contents {content_id} 0 R >>",
            page_w, page_h
        );
        let p_id = push_obj(&mut objects, p_dict.into_bytes());
        page_ids.push(p_id);
    }

    let kids: String = page_ids
        .iter()
        .map(|id| format!("{id} 0 R"))
        .collect::<Vec<_>>()
        .join(" ");
    objects[1] = format!("<< /Type /Pages /Kids [{kids}] /Count {} >>", page_ids.len()).into_bytes();
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>".to_vec();

    // Serialize PDF with exact byte offsets in xref table
    let mut pdf = Vec::with_capacity(32 * 1024);
    pdf.extend_from_slice(b"%PDF-1.4\n%\xE2\xE3\xCF\xD3\n");
    let mut offsets = Vec::with_capacity(objects.len() + 1);
    offsets.push(0_usize);
    for (idx, body) in objects.iter().enumerate() {
        offsets.push(pdf.len());
        let hdr = format!("{} 0 obj\n", idx + 1);
        pdf.extend_from_slice(hdr.as_bytes());
        pdf.extend_from_slice(body);
        pdf.extend_from_slice(b"\nendobj\n");
    }
    let xref_pos = pdf.len();
    let mut xref = format!("xref\n0 {}\n0000000000 65535 f \n", objects.len() + 1);
    for &off in &offsets[1..] {
        let _ = writeln!(xref, "{off:010} 00000 n ");
    }
    pdf.extend_from_slice(xref.as_bytes());
    let trailer = format!(
        "trailer\n<< /Size {} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n",
        objects.len() + 1
    );
    pdf.extend_from_slice(trailer.as_bytes());
    pdf
}
