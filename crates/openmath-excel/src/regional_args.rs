//! Arguments for scalar regional functions with row/column broadcasting.
use super::Sources;
#[path = "regional_eval.rs"]
mod regional_eval;
use crate::{Address, Value};
use ironcalc_base::expressions::{lexer::util::get_tokens, token::TokenType};

struct Operand {
    width: usize,
    values: Vec<Value>,
}

impl Operand {
    fn height(&self) -> usize {
        self.values.len() / self.width
    }

    fn at(&self, row: usize, col: usize) -> Option<&Value> {
        let x = if self.width == 1 { 0 } else { col };
        let y = if self.height() == 1 { 0 } else { row };
        if x >= self.width {
            return None;
        }
        self.values.get(y * self.width + x)
    }
}

fn literal(value: &Value) -> String {
    match value {
        Value::Text(s) => format!("\"{}\"", s.replace('"', "\"\"")),
        Value::Number(n) if *n == 0. => "0".to_owned(),
        _ => value.plain(),
    }
}

impl Sources<'_> {
    pub(super) fn phonetic(
        &self,
        args: &[String],
        scope: usize,
        model: Option<&ironcalc_base::Model<'_>>,
    ) -> Option<String> {
        let [arg] = args else {
            return Some("#VALUE!".into());
        };
        let mut source = arg.trim();
        while let Some(inner) = source
            .strip_prefix('(')
            .and_then(|rest| rest.strip_suffix(')'))
        {
            source = inner.trim();
        }
        let tokens = get_tokens(source);
        let reference = match tokens.as_slice() {
            [token] => match &token.token {
                TokenType::Reference {
                    sheet, row, column, ..
                } => Some((sheet.as_deref(), Address::new(*row as u32, *column as u32)?)),
                TokenType::Range { sheet, left, right } => Some((
                    sheet.as_deref(),
                    Address::new(
                        left.row.min(right.row) as u32,
                        left.column.min(right.column) as u32,
                    )?,
                )),
                _ => None,
            },
            _ if tokens.iter().any(|t| matches!(t.token, TokenType::Comma))
                && tokens.iter().all(|t| {
                    matches!(
                        t.token,
                        TokenType::Reference { .. }
                            | TokenType::Range { .. }
                            | TokenType::Comma
                            | TokenType::LeftParenthesis
                            | TokenType::RightParenthesis
                    )
                }) =>
            {
                return Some("#N/A".into());
            }
            _ => None,
        };
        let value = if let Some((sheet, address)) = reference {
            let owner = self.sheet(scope, sheet)?;
            if let Some(hint) = self
                .readings
                .get(owner)
                .and_then(|sheet| sheet.get(&address))
            {
                return Some(hint.as_ref().map_or_else(
                    || "#VALUE!".into(),
                    |text| literal(&Value::Text(text.to_string())),
                ));
            }
            if let Some(value) = self.constant(owner, address) {
                value.clone()
            } else if !self.may_spill[owner] && !self.populated[owner].contains(&address) {
                Value::Blank
            } else {
                regional_eval::read(model?, owner, address)?
            }
        } else {
            self.operand(source, scope)
                .or_else(|| regional_eval::read_operand(model?, self, scope, source))?
                .values
                .into_iter()
                .next()?
        };
        Some(if matches!(value, Value::Error(_)) {
            literal(&value)
        } else {
            literal(&Value::Text(value.plain()))
        })
    }

    fn local_value(&self, arg: &str, scope: usize) -> Option<Value> {
        let arg = arg.trim();
        if arg.is_empty() {
            return Some(Value::Blank);
        }
        if arg.eq_ignore_ascii_case("TRUE") {
            return Some(Value::Boolean(true));
        }
        if arg.eq_ignore_ascii_case("FALSE") {
            return Some(Value::Boolean(false));
        }
        if matches!(
            arg,
            "#VALUE!" | "#NUM!" | "#REF!" | "#N/A" | "#DIV/0!" | "#NULL!" | "#NAME?"
        ) {
            return Some(Value::Error(arg.to_owned()));
        }
        self.scalar(arg, scope)
            .or_else(|| crate::scalar::arithmetic(arg, scope, self))
    }

    fn operand(&self, arg: &str, scope: usize) -> Option<Operand> {
        let arg = arg.trim();
        let tokens = get_tokens(arg);
        if let [token] = tokens.as_slice()
            && let TokenType::Range { sheet, left, right } = &token.token
        {
            let owner = self.sheet(scope, sheet.as_deref())?;
            let start = Address::new(left.row as u32, left.column as u32)?;
            let end = Address::new(right.row as u32, right.column as u32)?;
            let range = crate::Range::new(start, end);
            if range.area() > 65_536 {
                return None;
            }
            let mut values = Vec::with_capacity(range.area() as usize);
            for row in range.start.row..=range.end.row {
                for col in range.start.col..=range.end.col {
                    let a = Address { row, col };
                    let value = match self.constant(owner, a) {
                        Some(v) => v.clone(),
                        None if !self.may_spill[owner]
                            && !self.populated[owner].contains(&a)
                            && !self.followers[owner].contains(&a) =>
                        {
                            Value::Blank
                        }
                        _ => return None,
                    };
                    values.push(value);
                }
            }
            return Some(Operand {
                width: range.size().0 as usize,
                values,
            });
        }
        if arg.starts_with('{') && arg.ends_with('}') {
            let offsets: Vec<_> = arg
                .char_indices()
                .map(|(i, _)| i)
                .chain([arg.len()])
                .collect();
            let mut start = 1;
            let mut values = Vec::new();
            let mut width = 0;
            let mut count = 0;
            for token in tokens {
                if !matches!(
                    token.token,
                    TokenType::Comma | TokenType::Semicolon | TokenType::RightBrace
                ) {
                    continue;
                }
                let end = *offsets.get(token.start as usize)?;
                let slice = arg.get(start..end)?;
                values.push(self.local_value(slice, scope)?);
                count += 1;
                if !matches!(token.token, TokenType::Comma) {
                    if width != 0 && width != count {
                        return None;
                    }
                    width = count;
                    count = 0;
                }
                start = *offsets.get(token.end as usize)?;
            }
            return (width > 0 && count == 0).then_some(Operand { width, values });
        }
        Some(Operand {
            width: 1,
            values: vec![self.local_value(arg, scope)?],
        })
    }

    pub(super) fn regional(
        &self,
        name: &str,
        args: &[String],
        current: usize,
        model: Option<&ironcalc_base::Model<'_>>,
    ) -> Option<String> {
        if (name == "EUROCONVERT" && !(3..=5).contains(&args.len()))
            || (name != "EUROCONVERT" && args.len() != 1)
        {
            return Some("#VALUE!".into());
        }
        let operands = args
            .iter()
            .map(|a| {
                self.operand(a, current)
                    .or_else(|| regional_eval::read_operand(model?, self, current, a))
            })
            .collect::<Option<Vec<_>>>()?;
        let height = operands.iter().map(Operand::height).max()?;
        let width = operands.iter().map(|a| a.width).max()?;
        if height.saturating_mul(width) > 65_536 {
            return None;
        }
        let mut output = String::new();
        let array = height * width > 1;
        if array {
            output.push('{');
        }
        let mut inputs = Vec::with_capacity(operands.len());
        for row in 0..height {
            if row > 0 {
                output.push(';');
            }
            for col in 0..width {
                if col > 0 {
                    output.push(',');
                }
                inputs.clear();
                inputs.extend(operands.iter().filter_map(|arg| arg.at(row, col)));
                if inputs.len() != args.len() {
                    output.push_str("#N/A");
                } else {
                    output.push_str(&literal(&crate::regional::apply(name, &inputs)));
                }
                if output.len() > 65_536 {
                    return None;
                }
            }
        }
        if array {
            output.push('}');
        }
        Some(output)
    }
}
