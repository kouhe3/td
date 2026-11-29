// (Unofficial) Rust side of the `json_value_parse` lane; the oracle is
// `tools/fixtures/json_value_parse_probe.cpp` over the real
// `td::get_json_value` / `td::get_input_json_value` / `td::get_json_string`
// from libtdcore.a (no `Td`, no actor).
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin json_value_parse_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/json_value_parse_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe. The parser is a
// port of `td::do_json_decode` (tdutils/td/utils/JsonBuilder.cpp:296-440) plus
// `json_string_decode` (JsonBuilder.cpp:138-227) and the `json_decode` wrapper
// (JsonBuilder.h:585-596); `to_double` is `td/utils/misc.cpp:101-113`, that is
// a `std::stringstream >>` (num_get) reading the literal; the encoder and
// `clean_input_string` come from `telegram_json_value_convert.rs`, which is the
// same round's port of `get_json_string` and `td/telegram/misc.cpp:76-160`.

use std::io::Write;

#[path = "../telegram_json_value_convert.rs"]
mod convert;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use convert::{convert_json_value, get_json_string, TdMember, TdValue, WireValue};
use script_tokens::{hex_digit, split_tokens, trim_line};

// td_api::jsonValue*::ID from td/generate/auto/td/telegram/td_api.h.
const ID_NULL: u32 = -92872499i32 as u32;
const ID_BOOLEAN: u32 = -2142186576i32 as u32;
const ID_NUMBER: u32 = -1010822033i32 as u32;
const ID_STRING: u32 = 1597947313u32;
const ID_ARRAY: u32 = -183913546i32 as u32;
const ID_OBJECT: u32 = 520252026u32;

fn class_id(value: &TdValue) -> u32 {
    match value {
        TdValue::Null => ID_NULL,
        TdValue::Bool(_) => ID_BOOLEAN,
        TdValue::Number(_) => ID_NUMBER,
        TdValue::Str(_) => ID_STRING,
        TdValue::Array(_) => ID_ARRAY,
        TdValue::Object(_) => ID_OBJECT,
    }
}

// --- td/telegram/JsonValue.cpp: parse --------------------------------------

/// `td/utils/misc.cpp:101-113`, `to_double`: `std::stringstream >> double`.
///
/// libstdc++'s `num_get` extracts the longest decimal number it can and then
/// converts it with `strtod`. Two details are visible from outside:
///
///   * an `e`/`E` that is not followed by at least one digit fails the whole
///     extraction, and the target variable is never assigned, so `"1e"` is
///     `0.0` and not `1.0`;
///   * everything after the extracted number is simply left in the stream
///     (`"1.2.3"` is `1.2`), and overflow is clamped to `+-DBL_MAX` by
///     libstdc++ rather than becoming an infinity.
fn to_double(token: &[u8]) -> f64 {
    let len = token.len();
    let mut pos = 0usize;
    if pos < len && (token[pos] == b'+' || token[pos] == b'-') {
        pos += 1;
    }
    let mut mantissa_digits = 0usize;
    while pos < len && token[pos].is_ascii_digit() {
        pos += 1;
        mantissa_digits += 1;
    }
    if pos < len && token[pos] == b'.' {
        pos += 1;
        while pos < len && token[pos].is_ascii_digit() {
            pos += 1;
            mantissa_digits += 1;
        }
    }
    if mantissa_digits == 0 {
        return 0.0;
    }
    if pos < len && (token[pos] == b'e' || token[pos] == b'E') {
        let mut end = pos + 1;
        if end < len && (token[end] == b'+' || token[end] == b'-') {
            end += 1;
        }
        if end >= len || !token[end].is_ascii_digit() {
            return 0.0;
        }
        while end < len && token[end].is_ascii_digit() {
            end += 1;
        }
        pos = end;
    }
    let text = std::str::from_utf8(&token[..pos]).expect("a number token is ASCII");
    match text.parse::<f64>() {
        Ok(value) if value.is_infinite() => {
            if value.is_sign_negative() {
                -f64::MAX
            } else {
                f64::MAX
            }
        }
        Ok(value) => value,
        Err(_) => 0.0,
    }
}

/// `td/utils/misc.h:208-218`, `hex_to_int`: 16 for anything that is not hex.
fn hex_to_int(c: u8) -> u32 {
    if c.is_ascii_digit() {
        return u32::from(c - b'0');
    }
    let lowered = c | 0x20;
    if (b'a'..=b'f').contains(&lowered) {
        return u32::from(lowered - b'a') + 10;
    }
    16
}

/// `td/utils/utf8.cpp:132-149`, `append_utf8_character_unsafe`: no surrogate or
/// range check, so a lone `\uD800` comes out as the three bytes `ed a0 80`.
fn push_utf8_unsafe(out: &mut Vec<u8>, code: u32) {
    if code <= 0x7f {
        out.push(code as u8);
    } else if code <= 0x7ff {
        out.push(0xc0 | (code >> 6) as u8);
        out.push(0x80 | (code & 0x3f) as u8);
    } else if code <= 0xffff {
        out.push(0xe0 | (code >> 12) as u8);
        out.push(0x80 | ((code >> 6) & 0x3f) as u8);
        out.push(0x80 | (code & 0x3f) as u8);
    } else {
        out.push(0xf0 | (code >> 18) as u8);
        out.push(0x80 | ((code >> 12) & 0x3f) as u8);
        out.push(0x80 | ((code >> 6) & 0x3f) as u8);
        out.push(0x80 | (code & 0x3f) as u8);
    }
}

struct Parser<'a> {
    data: &'a [u8],
    pos: usize,
}

impl<'a> Parser<'a> {
    fn new(data: &'a [u8]) -> Self {
        Parser { data, pos: 0 }
    }

    fn empty(&self) -> bool {
        self.pos >= self.data.len()
    }

    /// `Parser::peek_char` returns `0` at the end.
    fn peek(&self) -> u8 {
        *self.data.get(self.pos).unwrap_or(&0)
    }

    /// `Parser::skip_whitespaces` is `skip_till_not(" \t\r\n")`, no other byte.
    fn skip_whitespaces(&mut self) {
        while !self.empty() && matches!(self.data[self.pos], b' ' | b'\t' | b'\r' | b'\n') {
            self.pos += 1;
        }
    }

    fn try_skip(&mut self, c: u8) -> bool {
        if !self.empty() && self.data[self.pos] == c {
            self.pos += 1;
            true
        } else {
            false
        }
    }

    /// `JsonBuilder.cpp:138-227`, `json_string_decode`: decodes in place, so the
    /// decoded bytes are exactly the ones the original escape wrote, a lone
    /// surrogate included.
    fn decode_string(&mut self) -> Result<Vec<u8>, String> {
        if !self.try_skip(b'"') {
            return Err("Opening '\"' expected".to_string());
        }
        let mut out = Vec::new();
        loop {
            if self.empty() {
                return Err("Closing '\"' not found".to_string());
            }
            let c = self.data[self.pos];
            if c == b'"' {
                self.pos += 1;
                return Ok(out);
            }
            if c != b'\\' {
                out.push(c);
                self.pos += 1;
                continue;
            }
            self.pos += 1;
            if self.empty() {
                return Err("Closing '\"' not found".to_string());
            }
            match self.data[self.pos] {
                b'b' => {
                    out.push(0x08);
                    self.pos += 1;
                }
                b'f' => {
                    out.push(0x0c);
                    self.pos += 1;
                }
                b'n' => {
                    out.push(b'\n');
                    self.pos += 1;
                }
                b'r' => {
                    out.push(b'\r');
                    self.pos += 1;
                }
                b't' => {
                    out.push(b'\t');
                    self.pos += 1;
                }
                b'u' => {
                    self.pos += 1;
                    let mut num = self.read_hex4()?;
                    // A high surrogate followed by a second escape consumes it
                    // only when that escape is a low surrogate; otherwise the
                    // six bytes are handed back to the loop.
                    if 0xd7ff < num && num < 0xe000
                        && self.pos + 6 <= self.data.len()
                        && self.data[self.pos] == b'\\'
                        && self.data[self.pos + 1] == b'u'
                    {
                        let rewind = self.pos;
                        self.pos += 2;
                        let second = self.read_hex4()?;
                        if 0xd7ff < second && second < 0xe000 {
                            num = (((num & 0x3ff) << 10) | (second & 0x3ff)) + 0x10000;
                        } else {
                            self.pos = rewind;
                        }
                    }
                    push_utf8_unsafe(&mut out, num);
                }
                other => {
                    out.push(other);
                    self.pos += 1;
                }
            }
        }
    }

    fn read_hex4(&mut self) -> Result<u32, String> {
        if self.pos + 4 > self.data.len() {
            return Err("\\u has less than 4 symbols".to_string());
        }
        let mut num = 0u32;
        for _ in 0..4 {
            let digit = hex_to_int(self.data[self.pos]);
            self.pos += 1;
            if digit == 16 {
                return Err("Invalid \\u -- not hex digit".to_string());
            }
            num = num * 16 + digit;
        }
        Ok(num)
    }

    /// `JsonBuilder.cpp:296-440`, `do_json_decode`.
    fn decode(&mut self, max_depth: i32) -> Result<TdValue, String> {
        if max_depth < 0 {
            return Err("Too big object depth".to_string());
        }
        self.skip_whitespaces();
        match self.peek() {
            b'f' => {
                if self.starts_with(b"false") {
                    self.pos += 5;
                    Ok(TdValue::Bool(false))
                } else {
                    Err("Token starts with 'f' -- false expected".to_string())
                }
            }
            b't' => {
                if self.starts_with(b"true") {
                    self.pos += 4;
                    Ok(TdValue::Bool(true))
                } else {
                    Err("Token starts with 't' -- true expected".to_string())
                }
            }
            b'n' => {
                if self.starts_with(b"null") {
                    self.pos += 4;
                    Ok(TdValue::Null)
                } else {
                    Err("Token starts with 'n' -- null expected".to_string())
                }
            }
            b'"' => self.decode_string().map(TdValue::Str),
            b'[' => {
                self.pos += 1;
                self.skip_whitespaces();
                let mut values = Vec::new();
                if self.try_skip(b']') {
                    return Ok(TdValue::Array(values));
                }
                loop {
                    if self.empty() {
                        return Err("Unexpected string end".to_string());
                    }
                    values.push(Some(Box::new(self.decode(max_depth - 1)?)));
                    self.skip_whitespaces();
                    if self.try_skip(b']') {
                        break;
                    }
                    if self.try_skip(b',') {
                        self.skip_whitespaces();
                        continue;
                    }
                    if self.empty() {
                        return Err("Unexpected string end".to_string());
                    }
                    return Err("Unexpected symbol while parsing JSON Array".to_string());
                }
                Ok(TdValue::Array(values))
            }
            b'{' => {
                self.pos += 1;
                self.skip_whitespaces();
                let mut members = Vec::new();
                if self.try_skip(b'}') {
                    return Ok(TdValue::Object(members));
                }
                loop {
                    if self.empty() {
                        return Err("Unexpected string end".to_string());
                    }
                    let key = self.decode_string()?;
                    self.skip_whitespaces();
                    if !self.try_skip(b':') {
                        return Err("':' expected".to_string());
                    }
                    let value = self.decode(max_depth - 1)?;
                    members.push(Some(Box::new(TdMember {
                        key,
                        value: Some(Box::new(value)),
                    })));
                    self.skip_whitespaces();
                    if self.try_skip(b'}') {
                        break;
                    }
                    if self.try_skip(b',') {
                        self.skip_whitespaces();
                        continue;
                    }
                    if self.empty() {
                        return Err("Unexpected string end".to_string());
                    }
                    return Err("Unexpected symbol while parsing JSON Object".to_string());
                }
                Ok(TdValue::Object(members))
            }
            b'-' | b'+' | b'.' | b'0'..=b'9' => {
                let start = self.pos;
                while !self.empty()
                    && matches!(self.data[self.pos], b'-' | b'+' | b'.' | b'e' | b'E' | b'0'..=b'9')
                {
                    self.pos += 1;
                }
                Ok(TdValue::Number(to_double(&self.data[start..self.pos])))
            }
            0 => Err("Unexpected string end".to_string()),
            other => {
                if other < 127 {
                    Err(format!("Unexpected symbol '{}'", other as char))
                } else {
                    Err("Unexpected symbol".to_string())
                }
            }
        }
    }

    fn starts_with(&self, prefix: &[u8]) -> bool {
        self.data.len() >= self.pos + prefix.len() && &self.data[self.pos..self.pos + prefix.len()] == prefix
    }
}

/// `JsonBuilder.h:585-596`, `json_decode`: depth 100 and trailing content
/// rejected with one more message.
fn json_decode(text: &[u8]) -> Result<TdValue, String> {
    let mut parser = Parser::new(text);
    let value = parser.decode(100)?;
    parser.skip_whitespaces();
    if !parser.empty() {
        return Err("Expected string end".to_string());
    }
    Ok(value)
}

// --- the `str` spec grammar (same as json_value_convert_probe) --------------

struct SpecParser<'a> {
    data: &'a [u8],
    pos: usize,
}

impl<'a> SpecParser<'a> {
    fn new(data: &'a [u8]) -> Self {
        SpecParser { data, pos: 0 }
    }

    fn fail(&self, message: &str) -> ! {
        eprintln!(
            "bad spec: {message} at {} in {}",
            self.pos,
            String::from_utf8_lossy(self.data)
        );
        std::process::exit(2);
    }

    fn peek(&self) -> u8 {
        *self.data.get(self.pos).unwrap_or(&0)
    }

    fn try_skip(&mut self, c: u8) -> bool {
        if self.peek() == c && self.pos < self.data.len() {
            self.pos += 1;
            true
        } else {
            false
        }
    }

    fn expect(&mut self, c: u8) {
        if !self.try_skip(c) {
            self.fail("unexpected character");
        }
    }

    fn expect_literal(&mut self, literal: &[u8]) {
        if self.data.len() - self.pos < literal.len()
            || &self.data[self.pos..self.pos + literal.len()] != literal
        {
            self.fail("unexpected literal");
        }
        self.pos += literal.len();
    }

    fn read_hex_run(&mut self) -> Vec<u8> {
        let start = self.pos;
        while self.pos < self.data.len()
            && matches!(self.data[self.pos], b'0'..=b'9' | b'a'..=b'f')
        {
            self.pos += 1;
        }
        if (self.pos - start) % 2 != 0 {
            self.fail("odd hex run");
        }
        decode_hex(&self.data[start..self.pos])
    }

    fn read_bits16(&mut self) -> u64 {
        if self.data.len() - self.pos < 16 {
            self.fail("bits want 16 hex digits");
        }
        let mut bits = 0u64;
        for _ in 0..16 {
            let c = self.data[self.pos];
            self.pos += 1;
            bits = (bits << 4) | u64::from(hex_digit(c).unwrap_or_else(|| self.fail("bad hex digit")));
        }
        bits
    }

    fn parse_value(&mut self) -> TdValue {
        match self.peek() {
            b'n' => {
                self.expect_literal(b"null");
                TdValue::Null
            }
            b't' => {
                self.expect_literal(b"true");
                TdValue::Bool(true)
            }
            b'f' => {
                self.expect_literal(b"false");
                TdValue::Bool(false)
            }
            b'd' => {
                self.expect_literal(b"d:");
                TdValue::Number(f64::from_bits(self.read_bits16()))
            }
            b's' => {
                self.expect_literal(b"s:");
                TdValue::Str(self.read_hex_run())
            }
            b'a' => {
                self.expect_literal(b"a[");
                let mut values = Vec::new();
                if !self.try_skip(b']') {
                    loop {
                        values.push(Some(Box::new(self.parse_value())));
                        if !self.try_skip(b',') {
                            break;
                        }
                    }
                    self.expect(b']');
                }
                TdValue::Array(values)
            }
            b'o' => {
                self.expect_literal(b"o{");
                let mut members = Vec::new();
                if !self.try_skip(b'}') {
                    loop {
                        self.expect_literal(b"k:");
                        let key = self.read_hex_run();
                        self.expect(b':');
                        let value = Some(Box::new(self.parse_value()));
                        members.push(Some(Box::new(TdMember { key, value })));
                        if !self.try_skip(b',') {
                            break;
                        }
                    }
                    self.expect(b'}');
                }
                TdValue::Object(members)
            }
            _ => self.fail("unknown value"),
        }
    }
}

// --- output helpers --------------------------------------------------------

fn decode_hex(token: &[u8]) -> Vec<u8> {
    if token.len() % 2 != 0 {
        panic!("odd hex length");
    }
    token
        .chunks(2)
        .map(|pair| hex_digit(pair[0]).expect("bad hex digit") * 16 + hex_digit(pair[1]).expect("bad hex digit"))
        .collect()
}

/// `-` for the empty byte string, so every field stays non-empty.
fn hex_field(out: &mut Vec<u8>, data: &[u8]) {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    if data.is_empty() {
        out.push(b'-');
        return;
    }
    for byte in data {
        out.push(DIGITS[(byte >> 4) as usize]);
        out.push(DIGITS[(byte & 15) as usize]);
    }
}

/// The `input` dump grammar: `n` / `t` / `f` / `num:<16 hex>` / `str:<hex|->` /
/// `arr:[..]` / `obj:{<keyhex>=<value>,..}`.
fn dump_wire(out: &mut Vec<u8>, value: &WireValue) {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    match value {
        WireValue::Null => out.push(b'n'),
        WireValue::Bool(flag) => out.push(if *flag { b't' } else { b'f' }),
        WireValue::Number(number) => {
            out.extend_from_slice(b"num:");
            let bits = number.to_bits();
            for shift in (0..16).rev() {
                out.push(DIGITS[((bits >> (4 * shift)) & 15) as usize]);
            }
        }
        WireValue::Str(bytes) => {
            out.extend_from_slice(b"str:");
            hex_field(out, bytes);
        }
        WireValue::Array(values) => {
            out.extend_from_slice(b"arr:[");
            let mut first = true;
            for child in values {
                if !first {
                    out.push(b',');
                }
                first = false;
                match child.as_deref() {
                    None => out.extend_from_slice(b"null"),
                    Some(child) => dump_wire(out, child),
                }
            }
            out.push(b']');
        }
        WireValue::Object(members) => {
            out.extend_from_slice(b"obj:{");
            let mut first = true;
            for member in members {
                let Some(member) = member.as_deref() else {
                    continue;
                };
                if !first {
                    out.push(b',');
                }
                first = false;
                hex_field(out, &member.key);
                out.push(b'=');
                match member.value.as_deref() {
                    None => out.extend_from_slice(b"null"),
                    Some(value) => dump_wire(out, value),
                }
            }
            out.push(b'}');
        }
    }
}

// --- commands ---------------------------------------------------------------

fn error_line(message: &[u8]) -> Vec<u8> {
    let mut out = b"err code=0 msg=".to_vec();
    hex_field(&mut out, message);
    out
}

fn command_parse(raw: &[u8]) -> Vec<u8> {
    match json_decode(raw) {
        Err(message) => error_line(message.as_bytes()),
        Ok(value) => {
            let mut out = format!("ok cls={:08x} json=", class_id(&value)).into_bytes();
            let json = get_json_string(Some(&value));
            hex_field(&mut out, &json);
            out
        }
    }
}

fn command_input(raw: &[u8]) -> Vec<u8> {
    match json_decode(raw) {
        Err(message) => error_line(message.as_bytes()),
        Ok(value) => {
            let wire = convert_json_value(Some(Box::new(value)));
            let mut out = b"ok dump=".to_vec();
            dump_wire(&mut out, &wire);
            out
        }
    }
}

fn command_str(spec: &[u8]) -> Vec<u8> {
    let mut parser = SpecParser::new(spec);
    let value = parser.parse_value();
    if parser.pos != spec.len() {
        parser.fail("trailing bytes after the spec");
    }
    let mut out = b"ok json=".to_vec();
    let json = get_json_string(Some(&value));
    hex_field(&mut out, &json);
    out
}

fn command_strnull() -> Vec<u8> {
    let mut out = b"ok json=".to_vec();
    let json = get_json_string(None);
    hex_field(&mut out, &json);
    out
}

fn command_round(raw: &[u8]) -> Vec<u8> {
    let first = match json_decode(raw) {
        Err(message) => return error_line(message.as_bytes()),
        Ok(value) => get_json_string(Some(&value)),
    };
    let mut out = b"ok same=".to_vec();
    match json_decode(&first) {
        Err(message) => {
            out.push(b'0');
            out.extend_from_slice(b" e1=");
            hex_field(&mut out, &first);
            out.extend_from_slice(b" e2=err:");
            hex_field(&mut out, message.as_bytes());
        }
        Ok(value) => {
            let second = get_json_string(Some(&value));
            out.push(if first == second { b'1' } else { b'0' });
            out.extend_from_slice(b" e1=");
            hex_field(&mut out, &first);
            out.extend_from_slice(b" e2=");
            hex_field(&mut out, &second);
        }
    }
    out
}

/// `-` or an even number of lower-case hex digits.
fn parse_hex(token: &[u8]) -> Option<Vec<u8>> {
    if token == b"-" {
        return Some(Vec::new());
    }
    if token.len() % 2 != 0 {
        return None;
    }
    let mut out = Vec::with_capacity(token.len() / 2);
    for pair in token.chunks(2) {
        let high = hex_digit(pair[0])?;
        let low = hex_digit(pair[1])?;
        out.push(high * 16 + low);
    }
    Some(out)
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: json_value_parse_probe <script.txt>");
        std::process::exit(2);
    }
    let script = std::fs::read(&args[1]).expect("cannot read script");

    let mut stdout = std::io::BufWriter::new(std::io::stdout());
    for raw_line in script.split(|c| *c == b'\n') {
        let line = trim_line(raw_line);
        if line.is_empty() || line[0] == b'#' {
            continue;
        }
        let tokens = split_tokens(line);
        let output = match tokens[0] {
            b"parse" => match tokens.get(1).and_then(|token| parse_hex(token)) {
                Some(raw) => command_parse(&raw),
                None => error_line(b"bad hex"),
            },
            b"input" => match tokens.get(1).and_then(|token| parse_hex(token)) {
                Some(raw) => command_input(&raw),
                None => error_line(b"bad hex"),
            },
            b"str" => command_str(tokens.get(1).copied().unwrap_or(&[])),
            b"strnull" => command_strnull(),
            b"round" => match tokens.get(1).and_then(|token| parse_hex(token)) {
                Some(raw) => command_round(&raw),
                None => error_line(b"bad hex"),
            },
            _ => error_line(b"bad command"),
        };
        stdout.write_all(&output).unwrap();
        stdout.write_all(b"\n").unwrap();
    }
    stdout.flush().unwrap();
}