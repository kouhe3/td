// (Unofficial) Rust side of the `terms_of_service` lane; the oracle is
// `tools/fixtures/terms_of_service_probe.cpp` over the real
// `td/telegram/TermsOfService.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin terms_of_service_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/terms_of_service_probe.exe <script.txt>
//
// Measured behaviour this side reproduces:
//   1. the constructor copies the raw `dataJSON::data_` bytes as the id and
//      runs the text through `get_formatted_text(nullptr, ..., skip_trim =
//      false)`; the resulting text is what `FormattedText::is_empty()` is
//      about, and on empty text the id is cleared;
//   2. `min_user_age` is copied with no `MIN_AGE_CONFIRM_MASK` check and
//      `show_popup` is copied verbatim;
//   3. the object getter returns `None` iff the id is empty, otherwise
//      `termsOfService(formattedText(text, entities), min_age, popup)`.
//
// The text pipeline below is the exact subset of `fix_formatted_text` /
// `clean_input_string` / `strip_empty_characters` that the constructor's
// `get_formatted_text(nullptr, ..., skip_media_timestamps = true, skip_trim =
// false, source)` call reaches with the empty server entity list of this
// grammar:
//   * invalid UTF-8 makes `fix_formatted_text` fail; the fallback in
//     `get_formatted_text` retries `clean_input_string`, fails again, clears
//     the text and scans `find_entities("")` -- so the text is empty and no
//     entity is ever created (`skip_new_entities = true` too);
//   * control bytes 0..=0x20 except '\n' become ' ' and '\r' is dropped, then
//     U+2028..U+202E and U+0333/U+033F/U+034A are removed, then U+200E/U+200F
//     runs are folded into U+200C (`replace_offending_characters`);
//   * `remove_invalid_entities` (empty entity fast path) trims trailing ' ' and
//     '\n' and the constructor's `skip_trim = false` also trims leading ' '
//     and '\n';
//   * `is_empty_string` clears text made only of spaces and the "empty"
//     characters (U+200B..U+200F, U+202E, U+FEFF, U+00A0, plus the Unicode
//     space list of `strip_empty_characters`).
// The 35000-byte server limit is mirrored, not exercised: the corpus stays far
// below it because that limit belongs to the `fix_formatted_text` lane.
//
// The script has no flags token, so the oracle derives the TL flag as
// `min_age > 0 ? MIN_AGE_CONFIRM_MASK : 0`. This side only sees `<minage>`
// because the constructor's copy is unconditional; rule 2 is pinned by the
// negative min age row.
//
// Commands: `tos <hex id> <hex text> <minage> <popup>` (`-` is empty) and
// `tosnull`. Output:
//   tos id=<hex> minage=<v> popup=<0|1> empty=<0|1> obj=null
//   tos obj=<int32 class id> id=<hex> text=<hex> entities=<n> minage=<v> popup=<0|1>
//       [et=<off>,<len>,<type class id>]...

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{hex_digit, split_tokens, trim_line};

/// `td::td_api::termsOfService::ID` (`td/generate/auto/td/telegram/td_api.h`).
const TERMS_OF_SERVICE_ID: i32 = 739422597;

/// `fix_formatted_text`'s server-side length limit.
const TEXT_LENGTH_LIMIT: usize = 35000;

/// `td::td_api::help_termsOfService::MIN_AGE_CONFIRM_MASK` -- kept as
/// documentation of the flag the oracle derives from the sign of `<minage>`;
/// `TermsOfService` itself never reads it.
#[allow(dead_code)]
const MIN_AGE_CONFIRM_MASK: i32 = 2;

const SPACE_CHARACTERS: [&[u8; 3]; 19] = [
    b"\xe1\x9a\x80", // U+1680
    b"\xe1\xa0\x8e", // U+180E
    b"\xe2\x80\x80", // U+2000
    b"\xe2\x80\x81",
    b"\xe2\x80\x82",
    b"\xe2\x80\x83",
    b"\xe2\x80\x84",
    b"\xe2\x80\x85",
    b"\xe2\x80\x86",
    b"\xe2\x80\x87",
    b"\xe2\x80\x88",
    b"\xe2\x80\x89",
    b"\xe2\x80\x8a", // U+200A
    b"\xe2\x80\xae", // U+202E
    b"\xe2\x80\xaf", // U+202F
    b"\xe2\x81\x9f", // U+205F
    b"\xe2\xa0\x80", // U+2800
    b"\xe3\x80\x80", // U+3000
    b"\xef\xbf\xbc", // U+FFFC
];

fn is_utf8_first_code_unit(c: u8) -> bool {
    (c & 0xc0) != 0x80
}

/// `td::is_space` (`tdutils`): ' ', '\t', '\r', '\n', '\0', '\v'.
fn is_space(c: u8) -> bool {
    matches!(c, b' ' | b'\t' | b'\r' | b'\n' | 0x00 | 0x0b)
}

/// `td::replace_offending_characters` -- folds U+200E/U+200F runs into U+200C.
fn replace_offending_characters(text: &mut [u8]) {
    let size = text.len();
    let mut pos = 0;
    while pos < size {
        if text[pos] == 0xe2 && text.get(pos + 1) == Some(&0x80) && matches!(text.get(pos + 2), Some(&0x8e) | Some(&0x8f)) {
            while text.get(pos + 3) == Some(&0xe2)
                && text.get(pos + 4) == Some(&0x80)
                && matches!(text.get(pos + 5), Some(&0x8e) | Some(&0x8f))
            {
                text[pos + 2] = 0x8c;
                pos += 3;
            }
            pos += 2;
        }
        pos += 1;
    }
}

/// `td::clean_input_string` -- returns false (leaving the bytes alone) for
/// invalid UTF-8, otherwise returns the sanitized text.
fn clean_input_string(text: &mut Vec<u8>) -> bool {
    if std::str::from_utf8(text).is_err() {
        return false;
    }

    let size = text.len();
    let mut new_size = 0usize;
    let mut pos = 0usize;
    while pos < size {
        let c = text[pos];
        match c {
            // control characters (and ASCII space) become ' ', '\n' survives,
            // '\r' is dropped
            0..=9 | 11 | 12 | 14..=32 => {
                text[new_size] = b' ';
                new_size += 1;
            }
            b'\r' => {}
            _ => {
                if c == 0xe2 && pos + 2 < size && text[pos + 1] == 0x80 && (0xa8..=0xae).contains(&text[pos + 2]) {
                    // remove U+2028..U+202E
                    pos += 2;
                } else if c == 0xcc && pos + 1 < size && matches!(text[pos + 1], 0xb3 | 0xbf | 0x8a) {
                    // remove the vertical line characters U+0333/U+033F/U+034A
                    pos += 1;
                } else {
                    text[new_size] = text[pos];
                    new_size += 1;
                }
            }
        }
        if new_size >= TEXT_LENGTH_LIMIT - 3 && is_utf8_first_code_unit(text[new_size - 1]) {
            new_size -= 1;
            break;
        }
        pos += 1;
    }

    text.truncate(new_size);
    replace_offending_characters(text);
    true
}

/// `td::is_empty_string`: `strip_empty_characters(str, str.size()).empty()`.
fn is_empty_string(text: &[u8]) -> bool {
    // replace all occurrences of the Unicode space characters with ' '
    let mut mapped: Vec<u8> = Vec::with_capacity(text.len());
    let mut i = 0usize;
    while i < text.len() {
        if text[i] == 0xf3
            && i + 3 < text.len()
            && text[i + 1] == 0xa0
            && (text[i + 2] & 0xfe) == 0x80
        {
            // U+E0020..U+E007F (tag characters)
            mapped.push(b' ');
            i += 4;
            continue;
        }
        let mut replaced = false;
        if i + 2 < text.len() {
            for space in SPACE_CHARACTERS {
                if space[0] == text[i] && space[1] == text[i + 1] && space[2] == text[i + 2] {
                    // U+202E is only stripped by strip_empty_characters when
                    // strip_rtlo is set, which is_empty_string never does
                    if space != b"\xe2\x80\xae" {
                        mapped.push(b' ');
                        replaced = true;
                    }
                    break;
                }
            }
        }
        if replaced {
            i += 3;
            continue;
        }
        mapped.push(text[i]);
        i += 1;
    }

    // trim(utf8_truncate(trim(...), max_length)): max_length is the original
    // byte size, which is never smaller than the mapped size, so utf8_truncate
    // cannot cut anything here
    let mut begin = 0usize;
    let mut end = mapped.len();
    while begin < end && is_space(mapped[begin]) {
        begin += 1;
    }
    while begin < end && is_space(mapped[end - 1]) {
        end -= 1;
    }
    let trimmed = &mapped[begin..end];

    // is there any non-empty character?
    let mut pos = 0usize;
    loop {
        if pos == trimmed.len() {
            return true;
        }
        let c = trimmed[pos];
        if c == b' ' || c == b'\n' {
            pos += 1;
            continue;
        }
        if c == 0xe2 && trimmed.get(pos + 1) == Some(&0x80) {
            let next = trimmed.get(pos + 2).copied().unwrap_or(0);
            if (0x8b..=0x8f).contains(&next) || next == 0xae {
                pos += 3;
                continue;
            }
        }
        if c == 0xef && trimmed.get(pos + 1) == Some(&0xbb) && trimmed.get(pos + 2) == Some(&0xbf) {
            pos += 3;
            continue;
        }
        if c == 0xc2 && trimmed.get(pos + 1) == Some(&0xa0) {
            pos += 2;
            continue;
        }
        return false;
    }
}

/// `get_formatted_text(nullptr, text, {}, true, false, "TermsOfService")`.
fn formatted_text_text(raw: &[u8]) -> Vec<u8> {
    let mut result = raw.to_vec();
    if !clean_input_string(&mut result) {
        // fix_formatted_text failed; the fallback clears the text after the
        // retry fails as well, and `find_entities("")` finds nothing
        return Vec::new();
    }

    // remove_invalid_entities fast path with no entities: the last byte that is
    // neither ' ' nor '\n', or "all whitespace" => empty text
    let last = match result.iter().rposition(|&c| c != b'\n' && c != b' ') {
        Some(last) => last,
        None => return Vec::new(),
    };
    result.truncate(last + 1);

    // skip_trim = false: rtrim was applied above, now ltrim ' ' and '\n'
    let mut first = 0usize;
    while first < result.len() && (result[first] == b' ' || result[first] == b'\n') {
        first += 1;
    }
    let mut text = result[first..].to_vec();

    if is_empty_string(&text) {
        // allow_empty = true, allow_empty_string = false
        return Vec::new();
    }

    if text.len() > TEXT_LENGTH_LIMIT {
        let mut new_size = TEXT_LENGTH_LIMIT;
        while !is_utf8_first_code_unit(text[new_size]) {
            new_size -= 1;
        }
        text.truncate(new_size);
    }
    text
}

/// `td::TermsOfService`: `string id_; FormattedText text_; int32 min_user_age_ = 0;
/// bool show_popup_ = true;`
struct TermsOfService {
    id: Vec<u8>,
    text: Vec<u8>,
    min_user_age: i32,
    show_popup: bool,
}

/// `td::td_api::termsOfService`: the three fields plus the constant class id.
struct TermsOfServiceObject {
    text: Vec<u8>,
    min_user_age: i32,
    show_popup: bool,
}

impl TermsOfServiceObject {
    fn get_id(&self) -> i32 {
        TERMS_OF_SERVICE_ID
    }
}

impl TermsOfService {
    /// `TermsOfService() = default;`
    fn new() -> Self {
        Self { id: Vec::new(), text: Vec::new(), min_user_age: 0, show_popup: true }
    }

    /// `TermsOfService(telegram_api::object_ptr<help_termsOfService> &&)`.
    fn from_api(id: Vec<u8>, text: &[u8], min_age: i32, popup: bool) -> Self {
        let text = formatted_text_text(text);
        let mut id = id;
        if text.is_empty() {
            id.clear();
        }
        Self { id, text, min_user_age: min_age, show_popup: popup }
    }

    /// `get_terms_of_service_object()`.
    fn get_terms_of_service_object(&self) -> Option<TermsOfServiceObject> {
        if self.id.is_empty() {
            return None;
        }
        Some(TermsOfServiceObject {
            text: self.text.clone(),
            min_user_age: self.min_user_age,
            show_popup: self.show_popup,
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
        eprintln!("odd-length hex token");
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

fn append_terms(out: &mut Vec<u8>, tos: &TermsOfService) {
    match tos.get_terms_of_service_object() {
        None => {
            out.extend_from_slice(b"tos id=");
            append_hex(out, &tos.id);
            out.extend_from_slice(
                format!(
                    " minage={} popup={} empty={} obj=null\n",
                    tos.min_user_age,
                    tos.show_popup as i32,
                    tos.text.is_empty() as i32
                )
                .as_bytes(),
            );
        }
        Some(object) => {
            out.extend_from_slice(format!("tos obj={} id=", object.get_id()).as_bytes());
            append_hex(out, &tos.id);
            out.extend_from_slice(b" text=");
            append_hex(out, &object.text);
            // the constructor's `get_formatted_text` never creates an entity
            // (server entities are empty, skip_new_entities = true and the
            // error fallback scans the cleared text)
            out.extend_from_slice(b" entities=0");
            out.extend_from_slice(
                format!(
                    " minage={} popup={}\n",
                    object.min_user_age, object.show_popup as i32
                )
                .as_bytes(),
            );
        }
    }
}

fn main() {
    let mut args = std::env::args_os().skip(1);
    let path = match args.next() {
        Some(path) => path,
        None => {
            eprintln!("usage: terms_of_service_probe <script.txt>");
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
            b"tos" => {
                if tokens.len() != 5 {
                    eprintln!("bad tos command");
                    std::process::exit(2);
                }
                let id = decode_hex(tokens[1]);
                let text = decode_hex(tokens[2]);
                let min_age = parse_i32(tokens[3]);
                if tokens[4] != b"0" && tokens[4] != b"1" {
                    eprintln!("bad popup token");
                    std::process::exit(2);
                }
                let popup = tokens[4] == b"1";
                append_terms(&mut out, &TermsOfService::from_api(id, &text, min_age, popup));
            }
            b"tosnull" => {
                if tokens.len() != 1 {
                    eprintln!("bad tosnull command");
                    std::process::exit(2);
                }
                append_terms(&mut out, &TermsOfService::new());
            }
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }

    std::io::stdout().write_all(&out).unwrap();
}