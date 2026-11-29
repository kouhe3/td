// (Unofficial) Rust side of the `group_call_join_parameters` lane; the oracle is
// `tools/fixtures/group_call_join_parameters_probe.cpp` over the real
// `td/telegram/GroupCallJoinParameters.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin group_call_join_parameters_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/group_call_join_parameters_probe.exe <script.txt>
//
// Measured behaviour this side reproduces, in the same branch order:
//   1. a null `parameters` fails with `400 "Join parameters must be non-empty"`
//      only when `!allow_empty`; with `allow_empty` it is an all-default
//      success;
//   2. otherwise the payload goes through `clean_input_string` IN PLACE, whose
//      `check_utf8` equivalent (`std::str::from_utf8`) rejects invalid UTF-8
//      with `400 "Strings must be encoded in UTF-8"`, whatever `allow_empty` is;
//   3. THEN `payload.is_empty() || audio_source_id == 0` decides emptiness: with
//      `!allow_empty` the same `400 "Join parameters must be non-empty"`, with
//      `allow_empty` an all-default success -- the payload is dropped, not
//      echoed;
//   4. otherwise the four fields are copied: the cleaned payload,
//      `audio_source_id`, `is_muted`, `is_my_video_enabled`.
//
// `clean_input_string` is transcribed from `td/telegram/misc.cpp` (the same
// subset the already-judged `terms_of_service` bin carries): control bytes
// 0..=0x20 except '\n' become ' ', '\r' is dropped, U+2028..U+202E and
// U+0333/U+033F/U+034A are removed, U+200E/U+200F runs fold into U+200C, and
// the 35000-byte server limit truncates at the last first-code-unit. This lane
// judges the branch order around it, not the sanitizer.
//
// Commands: `gjp <hex payload> <audio i32> <muted 0|1> <video 0|1> <allow 0|1>`
// (`-` is empty) and `gjpnull <allow 0|1>`. Output:
//   gjp ok=1 payload=<hex> audio=<v> muted=<0|1> video=<0|1>
//   gjp err code=<c> msg=<text>

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{hex_digit, split_tokens, trim_line};

/// `clean_input_string`'s server-side length limit.
const TEXT_LENGTH_LIMIT: usize = 35000;

fn is_utf8_first_code_unit(c: u8) -> bool {
    (c & 0xc0) != 0x80
}

/// `td::replace_offending_characters` -- folds U+200E/U+200F runs into U+200C.
fn replace_offending_characters(text: &mut [u8]) {
    let size = text.len();
    let mut pos = 0;
    while pos < size {
        if text[pos] == 0xe2
            && text.get(pos + 1) == Some(&0x80)
            && matches!(text.get(pos + 2), Some(&0x8e) | Some(&0x8f))
        {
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
/// invalid UTF-8, otherwise sanitizes the text in place and returns true.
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

/// `td::td_api::groupCallJoinParameters` -- the four public fields the face reads.
struct ApiJoinParameters {
    payload: Vec<u8>,
    audio_source_id: i32,
    is_muted: bool,
    is_my_video_enabled: bool,
}

/// `td::GroupCallJoinParameters`: the copied result.
struct GroupCallJoinParameters {
    payload: Vec<u8>,
    audio_source: i32,
    is_muted: bool,
    is_my_video_enabled: bool,
}

impl GroupCallJoinParameters {
    /// `GroupCallJoinParameters result;`
    fn new() -> Self {
        Self { payload: Vec::new(), audio_source: 0, is_muted: false, is_my_video_enabled: false }
    }

    /// `get_group_call_join_parameters(object_ptr<groupCallJoinParameters> &&,
    /// bool allow_empty)`.
    fn get_group_call_join_parameters(
        parameters: Option<ApiJoinParameters>,
        allow_empty: bool,
    ) -> Result<Self, (i32, &'static str)> {
        let mut result = Self::new();
        match parameters {
            None => {
                if !allow_empty {
                    return Err((400, "Join parameters must be non-empty"));
                }
            }
            Some(mut parameters) => {
                if !clean_input_string(&mut parameters.payload) {
                    return Err((400, "Strings must be encoded in UTF-8"));
                }
                if parameters.payload.is_empty() || parameters.audio_source_id == 0 {
                    if !allow_empty {
                        return Err((400, "Join parameters must be non-empty"));
                    }
                } else {
                    result.payload = parameters.payload;
                    result.audio_source = parameters.audio_source_id;
                    result.is_muted = parameters.is_muted;
                    result.is_my_video_enabled = parameters.is_my_video_enabled;
                }
            }
        }
        Ok(result)
    }
}

fn parse_i32(token: &[u8]) -> i32 {
    std::str::from_utf8(token).unwrap().parse().unwrap()
}

fn parse_flag(token: &[u8]) -> bool {
    if token != b"0" && token != b"1" {
        eprintln!("bad flag token");
        std::process::exit(2);
    }
    token == b"1"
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

fn append_result(out: &mut Vec<u8>, result: Result<GroupCallJoinParameters, (i32, &'static str)>) {
    match result {
        Err((code, message)) => {
            out.extend_from_slice(format!("gjp err code={} msg={}\n", code, message).as_bytes());
        }
        Ok(parameters) => {
            out.extend_from_slice(b"gjp ok=1 payload=");
            append_hex(out, &parameters.payload);
            out.extend_from_slice(
                format!(
                    " audio={} muted={} video={}\n",
                    parameters.audio_source,
                    parameters.is_muted as i32,
                    parameters.is_my_video_enabled as i32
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
            eprintln!("usage: group_call_join_parameters_probe <script.txt>");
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
            b"gjp" => {
                if tokens.len() != 6 {
                    eprintln!("bad gjp command");
                    std::process::exit(2);
                }
                let parameters = ApiJoinParameters {
                    payload: decode_hex(tokens[1]),
                    audio_source_id: parse_i32(tokens[2]),
                    is_muted: parse_flag(tokens[3]),
                    is_my_video_enabled: parse_flag(tokens[4]),
                };
                let allow_empty = parse_flag(tokens[5]);
                append_result(
                    &mut out,
                    GroupCallJoinParameters::get_group_call_join_parameters(Some(parameters), allow_empty),
                );
            }
            b"gjpnull" => {
                if tokens.len() != 2 {
                    eprintln!("bad gjpnull command");
                    std::process::exit(2);
                }
                let allow_empty = parse_flag(tokens[1]);
                append_result(
                    &mut out,
                    GroupCallJoinParameters::get_group_call_join_parameters(None, allow_empty),
                );
            }
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }

    std::io::stdout().write_all(&out).unwrap();
}