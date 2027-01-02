use ssfmt::{
    DateSystem, FormatOptions,
    ast::{Color, NamedColor},
};

use crate::Value;

#[derive(Clone, Copy, Debug, Default)]
pub enum Locale {
    #[default]
    EnUs,
    RuRu,
}

pub struct NumberFormat {
    inner: ssfmt::NumberFormat,
    pattern: Option<crate::patterns::Pattern>,
    lower_period: bool,
    general: Option<ssfmt::NumberFormat>,
    options: FormatOptions,
}

#[derive(Clone, Debug, PartialEq, Eq, serde::Serialize)]
pub struct Formatted {
    pub text: String,
    pub color: Option<&'static str>,
}

impl NumberFormat {
    pub fn builtin(id: u32, date_1904: bool, locale: Locale) -> Option<Self> {
        let code = match (id, locale) {
            (14, Locale::RuRu) => "dd.mm.yyyy",
            (15, Locale::RuRu) => "dd-mmm-yy",
            _ => ssfmt::format_code_from_id(id)?,
        };
        Self::parse(code, date_1904, locale)
    }

    pub fn parse(code: &str, date_1904: bool, locale: Locale) -> Option<Self> {
        if code.len() > 512 {
            return None;
        }
        let mut mask = String::new();
        let mut quoted = false;
        let mut escaped = false;
        for ch in code.chars() {
            if escaped {
                escaped = false;
            } else if ch == '\\' {
                escaped = true;
            } else if ch == '"' {
                quoted = !quoted;
            } else if !quoted && ch == '|' {
                mask.push('\\');
            }
            mask.push(ch);
        }
        let inner = ssfmt::NumberFormat::parse(&mask).ok()?;
        let general = if inner.sections().len() == 1 && inner.sections()[0].condition.is_some() {
            ssfmt::NumberFormat::parse("General").ok()
        } else {
            None
        };
        let date_system = if date_1904 {
            DateSystem::Date1904
        } else {
            DateSystem::Date1900
        };
        let locale = match locale {
            Locale::EnUs => ssfmt::Locale::en_us(),
            Locale::RuRu => ssfmt::Locale {
                decimal_separator: ',',
                thousands_separator: '\u{a0}',
                currency_symbol: "₽",
                month_names_short: [
                    "янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя",
                    "дек",
                ],
                month_names_full: [
                    "январь",
                    "февраль",
                    "март",
                    "апрель",
                    "май",
                    "июнь",
                    "июль",
                    "август",
                    "сентябрь",
                    "октябрь",
                    "ноябрь",
                    "декабрь",
                ],
                day_names_short: ["вс", "пн", "вт", "ср", "чт", "пт", "сб"],
                day_names_full: [
                    "воскресенье",
                    "понедельник",
                    "вторник",
                    "среда",
                    "четверг",
                    "пятница",
                    "суббота",
                ],
                ..ssfmt::Locale::en_us()
            },
        };
        Some(Self {
            inner,
            general,
            pattern: crate::patterns::Pattern::parse(code),
            lower_period: code.contains("a/p"),
            options: FormatOptions {
                date_system,
                locale,
            },
        })
    }

    pub fn format(&self, value: &Value) -> Formatted {
        let (text, color) = match value {
            Value::Number(n) if n.is_finite() => (self.number(*n), self.color(*n)),
            Value::Text(text) => (self.inner.format_text(text, &self.options), None),
            _ => (value.plain(), None),
        };
        let text =
            if self.lower_period && matches!(value, Value::Number(_)) && text.ends_with(['A', 'P'])
            {
                let mut s = text;
                if let Some(ch) = s.pop() {
                    s.push(ch.to_ascii_lowercase());
                }
                s
            } else {
                text
            };
        Formatted { text, color }
    }

    fn number(&self, n: f64) -> String {
        if let Some(text) = self
            .pattern
            .as_ref()
            .and_then(|p| p.render(n, &self.options))
        {
            return text;
        }
        if let Some(general) = &self.general
            && self.inner.sections()[0]
                .condition
                .is_some_and(|c| !c.evaluate(n))
        {
            return general.format(n, &self.options);
        }
        if self.options.date_system == DateSystem::Date1904
            && (0.0..1.0).contains(&n)
            && self.inner.is_date_format()
            && self.inner.sections().len() == 1
            && !self.inner.sections()[0].metadata.has_elapsed_time
        {
            let options = FormatOptions {
                date_system: DateSystem::Date1900,
                locale: self.options.locale.clone(),
            };
            self.inner.format(n + 1462.0, &options)
        } else {
            let text = self.inner.format(n, &self.options);
            if n < 0. && self.general.is_some() && !text.starts_with('-') && !text.is_empty() {
                format!("-{text}")
            } else {
                text
            }
        }
    }

    fn color(&self, n: f64) -> Option<&'static str> {
        let sections = self.inner.sections();
        let color = if sections.iter().take(3).any(|s| s.condition.is_some()) {
            sections
                .iter()
                .take(3)
                .find(|s| s.condition.is_none_or(|c| c.evaluate(n)))?
                .color
        } else {
            let index = if n < 0.0 && sections.len() >= 2 {
                1
            } else if n == 0.0 && sections.len() >= 3 {
                2
            } else {
                0
            };
            sections.get(index)?.color
        };
        match color? {
            Color::Named(NamedColor::Black) => Some("#000000"),
            Color::Named(NamedColor::Blue) => Some("#0000ff"),
            Color::Named(NamedColor::Cyan) => Some("#00ffff"),
            Color::Named(NamedColor::Green) => Some("#008000"),
            Color::Named(NamedColor::Magenta) => Some("#ff00ff"),
            Color::Named(NamedColor::Red) => Some("#ff0000"),
            Color::Named(NamedColor::White) => Some("#ffffff"),
            Color::Named(NamedColor::Yellow) => Some("#ffff00"),
            Color::Indexed(_) => None,
        }
    }
}
