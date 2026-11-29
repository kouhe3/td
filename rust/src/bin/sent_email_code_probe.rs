// (Unofficial) Rust side of the `sent_email_code` lane; the oracle is
// `tools/fixtures/sent_email_code_probe.cpp` over the real
// `td/telegram/SentEmailCode.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin sent_email_code_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/sent_email_code_probe.exe <script.txt>
//
// Measured behaviour this side reproduces:
//   1. the object constructor copies the email address pattern verbatim and
//      takes the length, clamping `length < 0 || length >= 100` to 0 (the
//      window is [0, 100): 99 survives, 100 is reset); the C++ side logs the
//      mismatch and the `LOG(ERROR)` text goes to stderr, out of the criteria;
//   2. `is_empty()` is ONLY `email_address_pattern.is_empty()` -- the code
//      length never enters it;
//   3. `get_email_address_authentication_code_info_object()` is `None` when
//      empty, otherwise `emailAddressAuthenticationCodeInfo(pattern, length)`.
//
// The class id is `td::td_api::emailAddressAuthenticationCodeInfo::ID` from
// `td/generate/auto/td/telegram/td_api.h`, not lifted from oracle stdout.
//
// There is no CHECK/UNREACHABLE in the face, so there is no abort pair.
//
// Commands: `sec <hex pattern> <length>` (`-` is the empty pattern) and `def`.
// Output: `len=<v> empty=<0|1> obj=null` or
//         `obj=<int32 class id> pattern=<hex> length=<v>`.

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{hex_digit, split_tokens, trim_line};

/// `td::td_api::emailAddressAuthenticationCodeInfo::ID`
/// (`td/generate/auto/td/telegram/td_api.h`).
const EMAIL_ADDRESS_AUTHENTICATION_CODE_INFO_ID: i32 = 1151066659;

/// `td::SentEmailCode`: `string email_address_pattern_; int32 code_length_ = 0;`
struct SentEmailCode {
    email_address_pattern: Vec<u8>,
    code_length: i32,
}

/// `td::td_api::emailAddressAuthenticationCodeInfo`: the two fields plus the
/// constant class id.
struct EmailAddressAuthenticationCodeInfo {
    email_address_pattern: Vec<u8>,
    length: i32,
}

impl EmailAddressAuthenticationCodeInfo {
    fn get_id(&self) -> i32 {
        EMAIL_ADDRESS_AUTHENTICATION_CODE_INFO_ID
    }
}

impl SentEmailCode {
    /// `SentEmailCode() = default;`
    fn new() -> Self {
        Self { email_address_pattern: Vec::new(), code_length: 0 }
    }

    /// `SentEmailCode(telegram_api::object_ptr<account_sentEmailCode> &&)`:
    /// copy both fields, then reset an out-of-window length to 0.
    fn from_api(email_address_pattern: Vec<u8>, length: i32) -> Self {
        let mut code_length = length;
        if code_length < 0 || code_length >= 100 {
            code_length = 0;
        }
        Self { email_address_pattern, code_length }
    }

    /// `is_empty()`: only the pattern is looked at.
    fn is_empty(&self) -> bool {
        self.email_address_pattern.is_empty()
    }

    /// `get_email_address_authentication_code_info_object()`.
    fn get_email_address_authentication_code_info_object(&self) -> Option<EmailAddressAuthenticationCodeInfo> {
        if self.is_empty() {
            return None;
        }
        Some(EmailAddressAuthenticationCodeInfo {
            email_address_pattern: self.email_address_pattern.clone(),
            length: self.code_length,
        })
    }
}

fn parse_i32(token: &[u8]) -> i32 {
    std::str::from_utf8(token).unwrap().parse().unwrap()
}

fn decode_hex(token: &[u8]) -> Vec<u8> {
    if token == b"-" {
        return Vec::new();
    }
    if token.len() % 2 != 0 {
        eprintln!("odd-length hex pattern");
        std::process::exit(2);
    }
    let mut result = Vec::with_capacity(token.len() / 2);
    for pair in token.chunks(2) {
        let hi = match hex_digit(pair[0]) {
            Some(value) => value,
            None => {
                eprintln!("bad hex digit");
                std::process::exit(2);
            }
        };
        let lo = match hex_digit(pair[1]) {
            Some(value) => value,
            None => {
                eprintln!("bad hex digit");
                std::process::exit(2);
            }
        };
        result.push((hi << 4) | lo);
    }
    result
}

fn append_hex(out: &mut Vec<u8>, bytes: &[u8]) {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    for &byte in bytes {
        out.push(DIGITS[(byte >> 4) as usize]);
        out.push(DIGITS[(byte & 0x0f) as usize]);
    }
}

fn append_code(out: &mut Vec<u8>, code: &SentEmailCode) {
    match code.get_email_address_authentication_code_info_object() {
        None => {
            out.extend_from_slice(format!("len={} empty={} obj=null\n", code.code_length, code.is_empty() as i32).as_bytes());
        }
        Some(object) => {
            out.extend_from_slice(format!("obj={} pattern=", object.get_id()).as_bytes());
            append_hex(out, &object.email_address_pattern);
            out.extend_from_slice(format!(" length={}\n", object.length).as_bytes());
        }
    }
}

fn main() {
    let mut args = std::env::args_os().skip(1);
    let path = match args.next() {
        Some(path) => path,
        None => {
            eprintln!("usage: sent_email_code_probe <script.txt>");
            std::process::exit(2);
        }
    };
    let script = match std::fs::read(&path) {
        Ok(script) => script,
        Err(error) => {
            eprintln!("cannot read {:?}: {}", path, error);
            std::process::exit(2);
        }
    };

    let mut out: Vec<u8> = Vec::new();
    for raw_line in script.split(|c| *c == b'\n') {
        let line = trim_line(raw_line);
        if line.is_empty() || line[0] == b'#' {
            continue;
        }
        let tokens = split_tokens(line);
        match tokens[0] {
            b"sec" => {
                if tokens.len() != 3 {
                    eprintln!("bad sec command");
                    std::process::exit(2);
                }
                let pattern = decode_hex(tokens[1]);
                let length = parse_i32(tokens[2]);
                append_code(&mut out, &SentEmailCode::from_api(pattern, length));
            }
            b"def" => {
                if tokens.len() != 1 {
                    eprintln!("bad def command");
                    std::process::exit(2);
                }
                append_code(&mut out, &SentEmailCode::new());
            }
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }

    std::io::stdout().write_all(&out).unwrap();
}