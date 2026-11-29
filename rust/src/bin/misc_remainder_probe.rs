// (Unofficial) Rust side of the `misc_remainder` lane; the oracle is
// `tools/fixtures/misc_remainder_probe.cpp` over the real
// `td/telegram/misc.cpp`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin misc_remainder_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/misc_remainder_probe.exe <script.txt>
//
// Rules this side reproduces (docs/facts.md F312):
//   * `check_currency_amount` is a closed interval +-9999'9999'9999
//     (= 999'999'999'999, twelve nines);
//   * `validate_bot_language_code` accepts the empty string and exactly two
//     `a..z` bytes, everything else is `Error(400, "Invalid language code specified")`;
//   * `is_valid_color` is `0..=0xFFFFFF`;
//   * `get_premium_duration_month_count` is `max(1, days / 30)` with C++
//     truncating division, so -1 and 1 day both give 1;
//   * `get_premium_duration_day_count` maps `months <= 0 || months > 10000000`
//     to 7 and is `m * 30 + m / 3 + m / 12` otherwise;
//   * `find_authentication_codes` collects digit runs across `-` and keeps them
//     only when the digit count is 5..=7, walking the index exactly like the
//     C++ loop (the outer increment skips the character that broke the run);
//   * `is_empty_string` is `strip_empty_characters(str, str.size()).empty()`.

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{parse_name, split_tokens, trim_line};

const MAX_AMOUNT: i64 = 999_999_999_999;

fn check_currency_amount(amount: i64) -> bool {
    -MAX_AMOUNT <= amount && amount <= MAX_AMOUNT
}

/// `None` is `Status::OK()` (code 0, message "OK"); `Some(message)` is
/// `Error(400, message)`.
fn validate_bot_language_code(language_code: &[u8]) -> Option<&'static str> {
    if language_code.is_empty() {
        return None;
    }
    if language_code.len() == 2 && is_lower_a_to_z(language_code[0]) && is_lower_a_to_z(language_code[1]) {
        return None;
    }
    Some("Invalid language code specified")
}

/// `'a' <= c && c <= 'z'` on a signed `char`.
fn is_lower_a_to_z(c: u8) -> bool {
    b'a' <= c && c <= b'z'
}

fn is_valid_color(color: i32) -> bool {
    0 <= color && color <= 0xFF_FFFF
}

fn get_premium_duration_month_count(day_count: i32) -> i32 {
    std::cmp::max(1, day_count / 30)
}

fn get_premium_duration_day_count(month_count: i32) -> i32 {
    if month_count <= 0 || month_count > 10_000_000 {
        return 7;
    }
    month_count * 30 + month_count / 3 + month_count / 12
}

fn is_digit(c: u8) -> bool {
    b'0' <= c && c <= b'9'
}

/// Index walk identical to the C++ loop: the outer `i += 1` also moves past the
/// character that broke a run.
fn find_authentication_codes(text: &[u8], authentication_codes: &mut Vec<Vec<u8>>) {
    let mut i = 0;
    while i < text.len() {
        if is_digit(text[i]) {
            let mut code: Vec<u8> = Vec::new();
            while i < text.len() {
                if is_digit(text[i]) {
                    code.push(text[i]);
                    i += 1;
                    continue;
                }
                if text[i] == b'-' {
                    i += 1;
                    continue;
                }
                break;
            }
            if (5..=7).contains(&code.len()) {
                authentication_codes.push(code);
            }
        }
        i += 1;
    }
}

/// `td::strip_empty_characters`'s `space_characters` table.
const SPACE_CHARACTERS: [[u8; 3]; 19] = [
    *b"\xE1\x9A\x80", // U+1680 OGHAM SPACE MARK
    *b"\xE1\xA0\x8E", // U+180E MONGOLIAN VOWEL SEPARATOR
    *b"\xE2\x80\x80", // U+2000 EN QUAD
    *b"\xE2\x80\x81", // U+2001 EM QUAD
    *b"\xE2\x80\x82", // U+2002 EN SPACE
    *b"\xE2\x80\x83", // U+2003 EM SPACE
    *b"\xE2\x80\x84", // U+2004 THREE-PER-EM SPACE
    *b"\xE2\x80\x85", // U+2005 FOUR-PER-EM SPACE
    *b"\xE2\x80\x86", // U+2006 SIX-PER-EM SPACE
    *b"\xE2\x80\x87", // U+2007 FIGURE SPACE
    *b"\xE2\x80\x88", // U+2008 PUNCTUATION SPACE
    *b"\xE2\x80\x89", // U+2009 THIN SPACE
    *b"\xE2\x80\x8A", // U+200A HAIR SPACE
    *b"\xE2\x80\xAE", // U+202E RIGHT-TO-LEFT OVERRIDE (kept when strip_rtlo is false)
    *b"\xE2\x80\xAF", // U+202F NARROW NO-BREAK SPACE
    *b"\xE2\x81\x9F", // U+205F MEDIUM MATHEMATICAL SPACE
    *b"\xE2\xA0\x80", // U+2800 BRAILLE PATTERN BLANK
    *b"\xE3\x80\x80", // U+3000 IDEOGRAPHIC SPACE
    *b"\xEF\xBF\xBC", // U+FFFC OBJECT REPLACEMENT CHARACTER
];

fn can_be_first_table() -> [bool; 256] {
    let mut table = [false; 256];
    for space_ch in SPACE_CHARACTERS.iter() {
        table[space_ch[0] as usize] = true;
    }
    table[0xF3] = true;
    true;
    table
}

/// `td::is_space`: ' ', '\t', '\r', '\n', '\0', '\v'.
fn is_space(c: u8) -> bool {
    c == b' ' || c == b'\t' || c == b'\r' || c == b'\n' || c == 0 || c == 0x0B
}

/// `td::is_utf8_character_first_code_unit`.
fn is_utf8_character_first_code_unit(c: u8) -> bool {
    (c & 0xC0) != 0x80
}

fn trim(mut s: &[u8]) -> &[u8] {
    while let [first, rest @ ..] = s {
        if is_space(*first) {
            s = rest;
        } else {
            break;
        }
    }
    while let [rest @ .., last] = s {
        if is_space(*last) {
            s = rest;
        } else {
            break;
        }
    }
    s
}

/// `td::utf8_truncate` for a slice: cut at the first code unit of the
/// `length + 1`-th character.
fn utf8_truncate(s: &[u8], length: usize) -> &[u8] {
    if s.len() > length {
        let mut remaining = length;
        for (i, byte) in s.iter().enumerate() {
            if is_utf8_character_first_code_unit(*byte) {
                if remaining == 0 {
                    return &s[..i];
                }
                remaining -= 1;
            }
        }
    }
    s
}

/// `td::strip_empty_characters(str, max_length)` with `strip_rtlo = false`.
fn strip_empty_characters(str: &[u8], max_length: usize) -> Vec<u8> {
    let can_be_first = can_be_first_table();
    let mut buf = str.to_vec();

    // replace all occurrences of space characters with a space
    let mut i = 0;
    while i < buf.len() && !can_be_first[buf[i] as usize] {
        i += 1;
    }
    let mut new_len = i;
    while i < buf.len() {
        if can_be_first[buf[i] as usize] && i + 3 <= buf.len() {
            if buf[i] == 0xF3 {
                if buf[i + 1] == 0xA0 && (buf[i + 2] & 0xFE) == 0x80 && i + 4 <= buf.len() {
                    buf[new_len] = b' ';
                    new_len += 1;
                    i += 4;
                    continue;
                }
            } else {
                let mut found = false;
                for space_ch in SPACE_CHARACTERS.iter() {
                    if space_ch[0] == buf[i] && space_ch[1] == buf[i + 1] && space_ch[2] == buf[i + 2] {
                        if buf[i + 2] != 0xAE || buf[i + 1] != 0x80 || buf[i] != 0xE2 {
                            found = true;
                        }
                        break;
                    }
                }
                if found {
                    buf[new_len] = b' ';
                    new_len += 1;
                    i += 3;
                    continue;
                }
            }
        }
        buf[new_len] = buf[i];
        new_len += 1;
        i += 1;
    }
    buf.truncate(new_len);

    let trimmed = trim(utf8_truncate(trim(&buf), max_length));

    // check if there is some non-empty character
    let mut i = 0;
    loop {
        if i == trimmed.len() {
            // if all characters are empty, return an empty string
            return Vec::new();
        }
        if trimmed[i] == b' ' || trimmed[i] == b'\n' {
            i += 1;
            continue;
        }
        if trimmed[i] == 0xE2 && trimmed.get(i + 1) == Some(&0x80) {
            let next = *trimmed.get(i + 2).unwrap_or(&0);
            if (0x8B..=0x8F).contains(&next) || next == 0xAE {
                i += 3;
                continue;
            }
        }
        if trimmed[i] == 0xEF && trimmed.get(i + 1) == Some(&0xBB) && trimmed.get(i + 2) == Some(&0xBF) {
            i += 3;
            continue;
        }
        if trimmed[i] == 0xC2 && trimmed.get(i + 1) == Some(&0xA0) {
            i += 2;
            continue;
        }
        break;
    }
    trimmed.to_vec()
}

fn is_empty_string(str: &[u8]) -> bool {
    strip_empty_characters(str, str.len()).is_empty()
}

fn parse_i64(token: &[u8]) -> i64 {
    std::str::from_utf8(token).expect("bad number").parse::<i64>().expect("bad number")
}

fn parse_i32(token: &[u8]) -> i32 {
    std::str::from_utf8(token).expect("bad number").parse::<i32>().expect("bad number")
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: misc_remainder_probe <script.txt>");
        std::process::exit(2);
    }
    let script = match std::fs::read(&args[1]) {
        Ok(script) => script,
        Err(err) => {
            eprintln!("cannot open {}: {}", args[1], err);
            std::process::exit(2);
        }
    };

    let stdout = std::io::stdout();
    let mut out = std::io::BufWriter::new(stdout.lock());
    for raw_line in script.split(|c| *c == b'\n') {
        let line = trim_line(raw_line);
        if line.is_empty() || line[0] == b'#' {
            continue;
        }
        let tokens = split_tokens(line);
        let command = tokens[0];
        if command == b"cur" {
            let amount = parse_i64(tokens[1]);
            writeln!(out, "cur a={} valid={}", amount, u8::from(check_currency_amount(amount))).unwrap();
        } else if command == b"lang" {
            let text = parse_name(tokens[1]);
            match validate_bot_language_code(&text) {
                // `Status::OK()` carries message "OK"
                None => writeln!(out, "lang ok=1 code=0 msg=OK").unwrap(),
                Some(message) => writeln!(out, "lang ok=0 code=400 msg={}", message).unwrap(),
            }
        } else if command == b"color" {
            let color = parse_i32(tokens[1]);
            writeln!(out, "color c={} valid={}", color, u8::from(is_valid_color(color))).unwrap();
        } else if command == b"prem" {
            let months = parse_i32(tokens[1]);
            writeln!(
                out,
                "prem m={} days={}",
                months,
                get_premium_duration_day_count(months)
            )
            .unwrap();
        } else if command == b"premd" {
            let days = parse_i32(tokens[1]);
            writeln!(
                out,
                "premd d={} months={}",
                days,
                get_premium_duration_month_count(days)
            )
            .unwrap();
        } else if command == b"code" {
            let text = parse_name(tokens[1]);
            let mut codes: Vec<Vec<u8>> = Vec::new();
            find_authentication_codes(&text, &mut codes);
            write!(out, "code n={}", codes.len()).unwrap();
            for code in &codes {
                out.write_all(b" ").unwrap();
                out.write_all(code).unwrap();
            }
            out.write_all(b"\n").unwrap();
        } else if command == b"empty" {
            let text = parse_name(tokens[1]);
            writeln!(out, "empty v={}", u8::from(is_empty_string(&text))).unwrap();
        } else {
            eprintln!("unknown command {}", String::from_utf8_lossy(command));
            std::process::exit(2);
        }
    }
    out.flush().unwrap();
}