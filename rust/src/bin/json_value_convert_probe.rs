// (Unofficial) Rust side of the `json_value_convert` lane; the oracle is
// `tools/fixtures/json_value_convert_probe.cpp` over the real
// `td::convert_json_value_object` / `td::convert_json_value` / `td::get_json_string`
// from libtdcore.a (no `Td`, no actor).
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin json_value_convert_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/json_value_convert_probe.exe <script.txt>
//
// Same script language, same dump grammar and same stdout bytes as the C++
// probe; `--check <case>` exists only so the harness can compare "did the
// process abort" on a null pointer.

use std::io::Write;

#[path = "../telegram_json_value_convert.rs"]
mod telegram_json_value_convert;

use telegram_json_value_convert::*;

// --- hex / output helpers ---------------------------------------------------

fn hex_push(out: &mut Vec<u8>, data: &[u8]) {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    for byte in data {
        out.push(DIGITS[(byte >> 4) as usize]);
        out.push(DIGITS[(byte & 15) as usize]);
    }
}

fn hex_u64(out: &mut Vec<u8>, value: u64) {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    for shift in (0..16).rev() {
        out.push(DIGITS[((value >> (4 * shift)) & 15) as usize]);
    }
}

fn decode_hex(token: &[u8]) -> Vec<u8> {
    assert!(token.len() % 2 == 0, "odd hex length");
    token
        .chunks(2)
        .map(|pair| {
            let digit = |c: u8| match c {
                b'0'..=b'9' => c - b'0',
                b'a'..=b'f' => c - b'a' + 10,
                _ => panic!("bad hex digit"),
            };
            digit(pair[0]) * 16 + digit(pair[1])
        })
        .collect()
}

// --- spec parser (mirrors the C++ SpecParser) -------------------------------

struct Parser<'a> {
    data: &'a [u8],
    pos: usize,
}

impl<'a> Parser<'a> {
    fn new(data: &'a [u8]) -> Self {
        Parser { data, pos: 0 }
    }

    fn fail(&self, message: &str) -> ! {
        eprintln!(
            "bad spec: {message} at {} in {}",
            self.pos,
            String::from_utf8_lossy(self.data)
        );
        std::process::exit(2);
    }

    fn eof(&self) -> bool {
        self.pos >= self.data.len()
    }

    fn peek(&self) -> u8 {
        *self.data.get(self.pos).unwrap_or(&0)
    }

    fn try_skip(&mut self, c: u8) -> bool {
        if !self.eof() && self.peek() == c {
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
        if self.data.len() - self.pos < literal.len() || &self.data[self.pos..self.pos + literal.len()] != literal {
            self.fail("unexpected literal");
        }
        self.pos += literal.len();
    }

    fn read_hex_run(&mut self) -> Vec<u8> {
        let start = self.pos;
        while self.pos < self.data.len() && matches!(self.data[self.pos], b'0'..=b'9' | b'a'..=b'f') {
            self.pos += 1;
        }
        decode_hex(&self.data[start..self.pos])
    }

    fn read_bits16(&mut self) -> u64 {
        if self.data.len() - self.pos < 16 {
            self.fail("bits want 16 hex digits");
        }
        let mut value = 0u64;
        for index in 0..16 {
            let c = self.data[self.pos + index];
            let digit = match c {
                b'0'..=b'9' => c - b'0',
                b'a'..=b'f' => c - b'a' + 10,
                _ => self.fail("bad hex digit"),
            };
            value = value * 16 + u64::from(digit);
        }
        self.pos += 16;
        value
    }
}

fn parse_wire(p: &mut Parser) -> WireValue {
    match p.peek() {
        b'n' => {
            p.expect_literal(b"null");
            WireValue::Null
        }
        b't' => {
            p.expect_literal(b"true");
            WireValue::Bool(true)
        }
        b'f' => {
            p.expect_literal(b"false");
            WireValue::Bool(false)
        }
        b'd' => {
            p.expect_literal(b"d:");
            WireValue::Number(f64::from_bits(p.read_bits16()))
        }
        b's' => {
            p.expect_literal(b"s:");
            WireValue::Str(p.read_hex_run())
        }
        b'a' => {
            p.expect_literal(b"a[");
            let mut values = Vec::new();
            if !p.try_skip(b']') {
                loop {
                    values.push(Some(Box::new(parse_wire(p))));
                    if !p.try_skip(b',') {
                        break;
                    }
                }
                p.expect(b']');
            }
            WireValue::Array(values)
        }
        b'o' => {
            p.expect_literal(b"o{");
            let mut members = Vec::new();
            if !p.try_skip(b'}') {
                loop {
                    p.expect_literal(b"k:");
                    let key = p.read_hex_run();
                    p.expect(b':');
                    let value = Some(Box::new(parse_wire(p)));
                    members.push(Some(Box::new(WireMember { key, value })));
                    if !p.try_skip(b',') {
                        break;
                    }
                }
                p.expect(b'}');
            }
            WireValue::Object(members)
        }
        _ => p.fail("unknown value"),
    }
}

fn parse_td(p: &mut Parser) -> TdValue {
    match p.peek() {
        b'n' => {
            p.expect_literal(b"null");
            TdValue::Null
        }
        b't' => {
            p.expect_literal(b"true");
            TdValue::Bool(true)
        }
        b'f' => {
            p.expect_literal(b"false");
            TdValue::Bool(false)
        }
        b'd' => {
            p.expect_literal(b"d:");
            TdValue::Number(f64::from_bits(p.read_bits16()))
        }
        b's' => {
            p.expect_literal(b"s:");
            TdValue::Str(p.read_hex_run())
        }
        b'a' => {
            p.expect_literal(b"a[");
            let mut values = Vec::new();
            if !p.try_skip(b']') {
                loop {
                    values.push(Some(Box::new(parse_td(p))));
                    if !p.try_skip(b',') {
                        break;
                    }
                }
                p.expect(b']');
            }
            TdValue::Array(values)
        }
        b'o' => {
            p.expect_literal(b"o{");
            let mut members = Vec::new();
            if !p.try_skip(b'}') {
                loop {
                    p.expect_literal(b"k:");
                    let key = p.read_hex_run();
                    p.expect(b':');
                    let value = Some(Box::new(parse_td(p)));
                    members.push(Some(Box::new(TdMember { key, value })));
                    if !p.try_skip(b',') {
                        break;
                    }
                }
                p.expect(b'}');
            }
            TdValue::Object(members)
        }
        _ => p.fail("unknown value"),
    }
}

// --- canonical dumps (mirrors the C++ dump_td / dump_wire) ------------------

fn dump_td(value: Option<&TdValue>, out: &mut Vec<u8>) {
    let Some(value) = value else {
        out.push(b'M');
        return;
    };
    match value {
        TdValue::Null => out.push(b'N'),
        TdValue::Bool(flag) => {
            out.push(b'B');
            out.push(if *flag { b'1' } else { b'0' });
        }
        TdValue::Number(number) => {
            out.push(b'D');
            hex_u64(out, number.to_bits());
        }
        TdValue::Str(bytes) => {
            out.push(b'S');
            hex_push(out, bytes);
        }
        TdValue::Array(values) => {
            out.extend_from_slice(b"A[");
            for (index, child) in values.iter().enumerate() {
                if index > 0 {
                    out.push(b',');
                }
                dump_td(child.as_deref(), out);
            }
            out.push(b']');
        }
        TdValue::Object(members) => {
            out.extend_from_slice(b"O{");
            for (index, member) in members.iter().enumerate() {
                if index > 0 {
                    out.push(b',');
                }
                out.push(b'k');
                match member.as_deref() {
                    None => out.push(b'M'),
                    Some(member) => {
                        hex_push(out, &member.key);
                        out.push(b'=');
                        dump_td(member.value.as_deref(), out);
                    }
                }
            }
            out.push(b'}');
        }
    }
}

fn dump_wire(value: Option<&WireValue>, out: &mut Vec<u8>) {
    let Some(value) = value else {
        out.push(b'M');
        return;
    };
    match value {
        WireValue::Null => out.push(b'N'),
        WireValue::Bool(flag) => {
            out.push(b'B');
            out.push(if *flag { b'1' } else { b'0' });
        }
        WireValue::Number(number) => {
            out.push(b'D');
            hex_u64(out, number.to_bits());
        }
        WireValue::Str(bytes) => {
            out.push(b'S');
            hex_push(out, bytes);
        }
        WireValue::Array(values) => {
            out.extend_from_slice(b"A[");
            for (index, child) in values.iter().enumerate() {
                if index > 0 {
                    out.push(b',');
                }
                dump_wire(child.as_deref(), out);
            }
            out.push(b']');
        }
        WireValue::Object(members) => {
            out.extend_from_slice(b"O{");
            for (index, member) in members.iter().enumerate() {
                if index > 0 {
                    out.push(b',');
                }
                out.push(b'k');
                match member.as_deref() {
                    None => out.push(b'M'),
                    Some(member) => {
                        hex_push(out, &member.key);
                        out.push(b'=');
                        dump_wire(member.value.as_deref(), out);
                    }
                }
            }
            out.push(b'}');
        }
    }
}

fn emit(line: Vec<u8>) {
    let mut out = std::io::stdout();
    out.write_all(&line).unwrap();
    out.write_all(b"\n").unwrap();
    out.flush().unwrap();
}

fn check_case(name: &str) -> i32 {
    let mut out = std::io::stdout();
    out.write_all(b"before=null\n").unwrap();
    out.flush().unwrap();
    match name {
        "null_object" => {
            convert_json_value_object(None);
        }
        "null_member" => {
            convert_json_value_object(Some(Box::new(WireValue::Object(vec![None]))));
        }
        "null_array_element" => {
            convert_json_value_object(Some(Box::new(WireValue::Array(vec![None]))));
        }
        "null_td_member" => {
            convert_json_value(Some(Box::new(TdValue::Object(vec![None]))));
        }
        _ => {
            eprintln!("unknown check case");
            return 2;
        }
    }
    println!("survived=1");
    0
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() == 3 && args[1] == "--check" {
        std::process::exit(check_case(&args[2]));
    }
    if args.len() != 2 {
        eprintln!("usage: json_value_convert_probe <script.txt>");
        std::process::exit(2);
    }
    let script = std::fs::read(&args[1]).expect("cannot read script");

    for raw_line in script.split(|c| *c == b'\n') {
        let line: &[u8] = raw_line.trim_ascii();
        if line.is_empty() || line[0] == b'#' {
            continue;
        }
        let tokens: Vec<&[u8]> = line.split(|c| *c == b' ').filter(|token| !token.is_empty()).collect();
        match tokens[0] {
            b"wire" | b"tdo" | b"rt" => {
                if tokens.len() != 2 {
                    eprintln!("{:?} wants exactly one spec", String::from_utf8_lossy(tokens[0]));
                    std::process::exit(2);
                }
                let mut parser = Parser::new(tokens[1]);
                let mut out = Vec::new();
                match tokens[0] {
                    b"wire" => {
                        let wire = parse_wire(&mut parser);
                        let value = convert_json_value_object(Some(Box::new(wire)));
                        let json = get_json_string(Some(&value));
                        out.extend_from_slice(b"w2t json=");
                        hex_push(&mut out, &json);
                        out.extend_from_slice(b" dump=");
                        dump_td(Some(&value), &mut out);
                    }
                    b"tdo" => {
                        let value = parse_td(&mut parser);
                        let wire = convert_json_value(Some(Box::new(value)));
                        out.extend_from_slice(b"t2w dump=");
                        dump_wire(Some(&wire), &mut out);
                    }
                    _ => {
                        let value = parse_td(&mut parser);
                        let before = get_json_string(Some(&value));
                        let wire = convert_json_value(Some(Box::new(value)));
                        let back = convert_json_value_object(Some(Box::new(wire)));
                        let after = get_json_string(Some(&back));
                        out.extend_from_slice(b"rt before=");
                        hex_push(&mut out, &before);
                        out.extend_from_slice(b" after=");
                        hex_push(&mut out, &after);
                    }
                }
                if !parser.eof() {
                    eprintln!("trailing spec bytes");
                    std::process::exit(2);
                }
                emit(out);
            }
            b"tnull" => {
                let wire = convert_json_value(None);
                let mut out = Vec::new();
                out.extend_from_slice(b"tnull dump=");
                dump_wire(Some(&wire), &mut out);
                emit(out);
            }
            b"tnullelem" => {
                let wire = convert_json_value(Some(Box::new(TdValue::Array(vec![None]))));
                let mut out = Vec::new();
                out.extend_from_slice(b"tnullelem dump=");
                dump_wire(Some(&wire), &mut out);
                emit(out);
            }
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}