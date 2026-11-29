// (Unofficial) Rust side of the `passkey` lane; the oracle is
// `tools/fixtures/passkey_probe.cpp` over the real `td/telegram/Passkey.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin passkey_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/passkey_probe.exe <script.txt>
//
// Measured behaviour this side reproduces:
//   1. the constructor copies `id_`, `name_`, `added_date_` (= `date_`),
//      `last_usage_date_` and `software_custom_emoji_id_` (=
//      `software_emoji_id_`) verbatim, in that order;
//   2. the guard `if (!is_valid() && != CustomEmojiId())` is `!A && A` with
//      `A = is_valid()`: `is_valid()` is `id != 0`, `CustomEmojiId()` is
//      `id == 0`. It is kept written out (not simplified) so a future change
//      to either predicate would still be mirrored. The branch body is
//      unreachable; deleting the whole guard leaves every output line
//      identical (the lane's mutation record). The dual mutation is NOT
//      equivalent: `&&` -> `||` is the tautology `!A || A`, which resets every
//      id to 0.
//
// The class id is `td::td_api::passkey::ID` from
// `td/generate/auto/td/telegram/td_api.h`, not lifted from oracle stdout.
//
// There is no CHECK/UNREACHABLE in the face, so there is no abort pair.
//
// Commands: `pk <hex id> <hex name> <added> <used> <emoji>` (`-` is the empty
// string). Output: `pk id=<hex> name=<hex> added=<v> used=<v> emoji=<v>
// obj=<int32 class id> outid=<hex> outname=<hex> outadded=<v> outused=<v>
// outemoji=<v>`, the `out*=` group read from a second `get_passkey_object()`
// call (the getter is const and copies, so both groups must agree).

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{hex_digit, split_tokens, trim_line};

/// `td::td_api::passkey::ID` (`td/generate/auto/td/telegram/td_api.h`).
const PASSKEY_ID: i32 = -1200601505;

/// `td::CustomEmojiId`: a single `int64 id` with default value 0.
#[derive(Clone, Copy, Default, PartialEq, Eq)]
struct CustomEmojiId {
    id: i64,
}

impl CustomEmojiId {
    /// `bool is_valid() const { return id != 0; }`
    fn is_valid(&self) -> bool {
        self.id != 0
    }
}

/// `td::Passkey`: the five members of the C++ class.
struct Passkey {
    id: Vec<u8>,
    name: Vec<u8>,
    added_date: i32,
    last_usage_date: i32,
    software_custom_emoji_id: CustomEmojiId,
}

/// `td::td_api::passkey`: the five fields plus the constant class id.
struct PasskeyObject {
    id: Vec<u8>,
    name: Vec<u8>,
    addition_date: i32,
    last_usage_date: i32,
    software_icon_custom_emoji_id: i64,
}

impl Passkey {
    /// `Passkey(telegram_api::object_ptr<telegram_api::passkey> &&)`.
    fn from_api(id: Vec<u8>, name: Vec<u8>, added_date: i32, last_usage_date: i32, emoji: i64) -> Self {
        let mut software_custom_emoji_id = CustomEmojiId { id: emoji };
        // Faithful transcription of the C++ guard. `!is_valid()` is `id == 0`
        // and `CustomEmojiId()` is `id == 0`, so the condition is `!A && A`
        // with `A = is_valid()`: it never fires. Deliberately not simplified --
        // a change to either predicate must be mirrored, not silently dropped.
        if !software_custom_emoji_id.is_valid() && software_custom_emoji_id != CustomEmojiId::default() {
            software_custom_emoji_id = CustomEmojiId::default();
        }
        Self { id, name, added_date, last_usage_date, software_custom_emoji_id }
    }

    /// `get_passkey_object()`: copies every stored member out.
    fn get_passkey_object(&self) -> PasskeyObject {
        PasskeyObject {
            id: self.id.clone(),
            name: self.name.clone(),
            addition_date: self.added_date,
            last_usage_date: self.last_usage_date,
            software_icon_custom_emoji_id: self.software_custom_emoji_id.id,
        }
    }
}

fn parse_i64(token: &[u8]) -> i64 {
    std::str::from_utf8(token).unwrap().parse().unwrap()
}

fn decode_hex(token: &[u8]) -> Vec<u8> {
    if token == b"-" {
        return Vec::new();
    }
    if token.len() % 2 != 0 {
        eprintln!("odd-length hex string");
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

fn append_passkey(out: &mut Vec<u8>, passkey: &Passkey) {
    let first = passkey.get_passkey_object();
    let second = passkey.get_passkey_object();
    out.extend_from_slice(b"pk id=");
    append_hex(out, &first.id);
    out.extend_from_slice(b" name=");
    append_hex(out, &first.name);
    out.extend_from_slice(
        format!(
            " added={} used={} emoji={} obj={} outid=",
            first.addition_date, first.last_usage_date, first.software_icon_custom_emoji_id, PASSKEY_ID
        )
        .as_bytes(),
    );
    append_hex(out, &second.id);
    out.extend_from_slice(b" outname=");
    append_hex(out, &second.name);
    out.extend_from_slice(
        format!(
            " outadded={} outused={} outemoji={}\n",
            second.addition_date, second.last_usage_date, second.software_icon_custom_emoji_id
        )
        .as_bytes(),
    );
}

fn main() {
    let mut args = std::env::args_os().skip(1);
    let path = match args.next() {
        Some(path) => path,
        None => {
            eprintln!("usage: passkey_probe <script.txt>");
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
            b"pk" => {
                if tokens.len() != 6 {
                    eprintln!("bad pk command");
                    std::process::exit(2);
                }
                let id = decode_hex(tokens[1]);
                let name = decode_hex(tokens[2]);
                let added_date = parse_i64(tokens[3]) as i32;
                let last_usage_date = parse_i64(tokens[4]) as i32;
                let emoji = parse_i64(tokens[5]);
                let passkey = Passkey::from_api(id, name, added_date, last_usage_date, emoji);
                append_passkey(&mut out, &passkey);
            }
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }
    let stdout = std::io::stdout();
    let mut lock = stdout.lock();
    match lock.write_all(&out) {
        Ok(()) => {}
        Err(error) => {
            eprintln!("cannot write output: {}", error);
            std::process::exit(2);
        }
    }
}