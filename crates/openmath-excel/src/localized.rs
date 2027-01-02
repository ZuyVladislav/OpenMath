//! Localized Excel function names (Russian -> invariant English) and argument separator normalization.
use std::borrow::Cow;

pub const RUSSIAN_FUNCTIONS: &[(&str, &str)] = &[
    ("СУММ", "SUM"),
    ("БАТТЕКСТ", "BAHTTEXT"),
    ("ПЕРЕСЧЕТЕВРО", "EUROCONVERT"),
    ("СРЗНАЧ", "AVERAGE"),
    ("ЕСЛИ", "IF"),
    ("ЕСЛИОШИБКА", "IFERROR"),
    ("ЕСЛИНД", "IFNA"),
    ("ЕСЛИМН", "IFS"),
    ("ПЕРЕКЛЮЧ", "SWITCH"),
    ("ВЫБОР", "CHOOSE"),
    ("ВПР", "VLOOKUP"),
    ("ГПР", "HLOOKUP"),
    ("ПРОСМОТРX", "XLOOKUP"),
    ("ПРОСМОТРХ", "XLOOKUP"),
    ("ПОИСКПОЗ", "MATCH"),
    ("ПОИСКПОЗX", "XMATCH"),
    ("ПОИСКПОЗХ", "XMATCH"),
    ("ИНДЕКС", "INDEX"),
    ("СМЕЩ", "OFFSET"),
    ("ДВССЫЛ", "INDIRECT"),
    ("ФИЛЬТР", "FILTER"),
    ("УНИК", "UNIQUE"),
    ("СОРТ", "SORT"),
    ("СОРТПО", "SORTBY"),
    ("ПОСЛЕД", "SEQUENCE"),
    ("СЛМАССИВ", "RANDARRAY"),
    ("ЛЯМБДА", "LAMBDA"),
    ("ПУСТЬ", "LET"),
    ("ТРАНСП", "TRANSPOSE"),
    ("МОБР", "MINVERSE"),
    ("МОПРЕД", "MDETERM"),
    ("МУМНОЖ", "MMULT"),
    ("СЧЕТ", "COUNT"),
    ("СЧЕТЗ", "COUNTA"),
    ("СЧЕТЕСЛИ", "COUNTIF"),
    ("СЧЕТЕСЛИМН", "COUNTIFS"),
    ("СУММЕСЛИ", "SUMIF"),
    ("СУММЕСЛИМН", "SUMIFS"),
    ("СРЗНАЧЕСЛИ", "AVERAGEIF"),
    ("СРЗНАЧЕСЛИМН", "AVERAGEIFS"),
    ("СУММПРОИЗВ", "SUMPRODUCT"),
    ("ПРОИЗВЕД", "PRODUCT"),
    ("ПРОМЕЖУТОЧНЫЕ.ИТОГИ", "SUBTOTAL"),
    ("МАКС", "MAX"),
    ("МИН", "MIN"),
    ("МЕДИАНА", "MEDIAN"),
    ("ОКРУГЛ", "ROUND"),
    ("ОКРУГЛВВЕРХ", "ROUNDUP"),
    ("ОКРУГЛВНИЗ", "ROUNDDOWN"),
    ("ОКРВВЕРХ", "CEILING"),
    ("ОКРВНИЗ", "FLOOR"),
    ("ОКРВВЕРХ.МАТ", "CEILING.MATH"),
    ("ОКРВНИЗ.МАТ", "FLOOR.MATH"),
    ("ЦЕЛОЕ", "INT"),
    ("ОТБР", "TRUNC"),
    ("АБС", "ABS"),
    ("ЗНАК", "SIGN"),
    ("КОРЕНЬ", "SQRT"),
    ("ОСТАТ", "MOD"),
    ("СТЕПЕНЬ", "POWER"),
    ("ПИ", "PI"),
    ("ЛОГ", "LOG"),
    ("ЛОГ10", "LOG10"),
    ("И", "AND"),
    ("ИЛИ", "OR"),
    ("НЕ", "NOT"),
    ("ИСТИНА", "TRUE"),
    ("ЛОЖЬ", "FALSE"),
    ("ЕПУСТО", "ISBLANK"),
    ("ЕЧИСЛО", "ISNUMBER"),
    ("ЕТЕКСТ", "ISTEXT"),
    ("ЕЛОГИЧ", "ISLOGICAL"),
    ("ЕОШ", "ISERR"),
    ("ЕОШИБКА", "ISERROR"),
    ("ЕНД", "ISNA"),
    ("ДАТА", "DATE"),
    ("ГОД", "YEAR"),
    ("МЕСЯЦ", "MONTH"),
    ("ДЕНЬ", "DAY"),
    ("СЕГОДНЯ", "TODAY"),
    ("ДАТАМЕС", "EDATE"),
    ("КОНМЕСЯЦА", "EOMONTH"),
    ("РАЗНДАТ", "DATEDIF"),
    ("ДОЛЯГОДА", "YEARFRAC"),
    ("ЧИСТРАБДНИ.МЕЖД", "NETWORKDAYS.INTL"),
    ("РАБДЕНЬ.МЕЖД", "WORKDAY.INTL"),
    ("ЧИСТРАБДНИ", "NETWORKDAYS"),
    ("РАБДЕНЬ", "WORKDAY"),
    ("НОМНЕДЕЛИ.ISO", "ISOWEEKNUM"),
    ("ПЛТ", "PMT"),
    ("ПРПЛТ", "IPMT"),
    ("ОСПЛТ", "PPMT"),
    ("КПЕР", "NPER"),
    ("СТАВКА", "RATE"),
    ("ВСД", "IRR"),
    ("ЧПС", "NPV"),
    ("ЧИСТВНДОХ", "XIRR"),
    ("ЧИСТНЗ", "XNPV"),
    ("ПС", "PV"),
    ("БС", "FV"),
    ("ЭФФЕКТ", "EFFECT"),
    ("НОМИНАЛ", "NOMINAL"),
    ("КОРРЕЛ", "CORREL"),
    ("НАКЛОН", "SLOPE"),
    ("ОТРЕЗОК", "INTERCEPT"),
    ("ПРЕДСКАЗ.ЛИНЕЙН", "FORECAST.LINEAR"),
    ("СТАНДОТКЛОН.Г", "STDEV.P"),
    ("СТАНДОТКЛОН.В", "STDEV.S"),
    ("ДИСП.Г", "VAR.P"),
    ("ДИСП.В", "VAR.S"),
    ("РАНГ.РВ", "RANK.EQ"),
    ("РАНГ.СР", "RANK.AVG"),
    ("ПРОЦЕНТИЛЬ.ВКЛ", "PERCENTILE.INC"),
    ("ПРОЦЕНТИЛЬ.ИСКЛ", "PERCENTILE.EXC"),
    ("КВАРТИЛЬ.ВКЛ", "QUARTILE.INC"),
    ("КВАРТИЛЬ.ИСКЛ", "QUARTILE.EXC"),
    ("НОРМ.СТ.РАСП", "NORM.S.DIST"),
    ("НОРМ.СТ.ОБР", "NORM.S.INV"),
    ("СТРОКА", "ROW"),
    ("СТОЛБЕЦ", "COLUMN"),
    ("СТРОКИ", "ROWS"),
    ("ЧСТРОК", "ROWS"),
    ("ДЛСТР", "LEN"),
    ("СЖПРОБЕЛЫ", "TRIM"),
    ("ТЕКСТ", "TEXT"),
    ("ЗНАЧЕН", "VALUE"),
    ("ЛЕВСИМВ", "LEFT"),
    ("ПРАВСИМВ", "RIGHT"),
    ("ПСТР", "MID"),
    ("ПОИСК", "SEARCH"),
    ("НАЙТИ", "FIND"),
    ("ПРОПИСН", "UPPER"),
    ("СТРОЧН", "LOWER"),
    ("ПРОПНАЧ", "PROPER"),
    ("ПОВТОР", "REPT"),
    ("ЗАМЕНИТЬ", "REPLACE"),
    ("СЦЕПИТЬ", "CONCATENATE"),
    ("ПОДСТАВИТЬ", "SUBSTITUTE"),
    ("ТЕКСТДО", "TEXTBEFORE"),
    ("ТЕКСТПОСЛЕ", "TEXTAFTER"),
    ("ТЕКСТРАЗД", "TEXTSPLIT"),
    ("ОБЪЕДИНИТЬ", "TEXTJOIN"),
];

/// Preserves sheet names, string constants, and structured table column labels.
pub fn invariant_formula(source: &str) -> Cow<'_, str> {
    if source.is_ascii() && !source.contains("[@") && !source.contains(';') {
        return Cow::Borrowed(source);
    }
    let mut buf = String::with_capacity(source.len());
    let mut i = 0;
    let mut local_call = None;
    let mut call_stack = Vec::new();
    let mut braces = 0u32;
    let mut semis = Vec::new();
    let mut commas = Vec::new();
    while i < source.len() {
        let rest = &source[i..];
        let ch = rest.chars().next().unwrap();
        if ch == '"' || ch == '\'' {
            let start = i;
            i += 1;
            while i < source.len() {
                let c = source[i..].chars().next().unwrap();
                i += c.len_utf8();
                if c == ch {
                    if source[i..].starts_with(ch) {
                        i += 1;
                    } else {
                        break;
                    }
                }
            }
            buf.push_str(&source[start..i]);
        } else if ch == '[' {
            let mut level = 1;
            let start = i;
            i += 1;
            while i < source.len() && level > 0 {
                let c = source[i..].chars().next().unwrap();
                i += c.len_utf8();
                if c == '\'' && source[i..].starts_with(['[', ']', '\'', '#', '@']) {
                    i += 1
                } else if c == '[' {
                    level += 1
                } else if c == ']' {
                    level -= 1
                }
            }
            let token = &source[start..i];
            if let Some(col) = token
                .strip_prefix("[@")
                .and_then(|s| s.strip_suffix(']'))
                .filter(|s| !s.is_empty() && level == 0)
            {
                buf.push_str("[[#This Row],");
                if col.starts_with('[') {
                    buf.push_str(col);
                } else {
                    buf.push('[');
                    buf.push_str(col);
                    buf.push(']');
                }
                buf.push(']');
            } else {
                buf.push_str(token);
            }
        } else if ch.is_alphabetic() || ch == '_' {
            let n = rest
                .find(|c: char| !c.is_alphanumeric() && !matches!(c, '_' | '.'))
                .unwrap_or(rest.len());
            let name = &rest[..n];
            i += n;
            if !name.is_ascii() {
                let upper = name.to_uppercase().replace('Ё', "Е");
                let trailing = source[i..].trim_start();
                if trailing.starts_with('(') {
                    if let Some((_, canonical)) =
                        RUSSIAN_FUNCTIONS.iter().find(|(k, _)| *k == upper)
                    {
                        local_call = Some(*canonical == "BAHTTEXT");
                        buf.push_str(canonical);
                        continue;
                    }
                } else if !trailing.starts_with('!')
                    && !buf.ends_with('!')
                    && matches!(upper.as_str(), "ИСТИНА" | "ЛОЖЬ")
                {
                    buf.push_str(if upper == "ИСТИНА" { "TRUE" } else { "FALSE" });
                    continue;
                }
            }
            buf.push_str(name);
        } else {
            match ch {
                '(' => call_stack.push(local_call.take()),
                ')' => {
                    call_stack.pop();
                }
                '{' => braces += 1,
                '}' => braces = braces.saturating_sub(1),
                ';' if braces == 0 => semis.push(buf.len()),
                ',' if braces == 0
                    && i > 0
                    && source.as_bytes()[i - 1].is_ascii_digit()
                    && source.as_bytes().get(i + 1).is_some_and(u8::is_ascii_digit) =>
                {
                    if call_stack.last() == Some(&Some(true)) {
                        buf.push('.');
                        i += 1;
                        continue;
                    }
                    if call_stack.last().is_none_or(Option::is_some) {
                        commas.push(buf.len())
                    }
                }
                _ => {}
            }
            buf.push(ch);
            i += ch.len_utf8();
        }
    }
    if !semis.is_empty() {
        for index in semis {
            buf.replace_range(index..index + 1, ",");
        }
        for index in commas {
            buf.replace_range(index..index + 1, ".");
        }
    }
    Cow::Owned(buf)
}
