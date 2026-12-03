// (Unofficial) Rust side of the `keyboard_button` lane; the oracle is
// `tools/fixtures/keyboard_button_probe.cpp` over the real
// `td/telegram/KeyboardButton.hpp` and `RequestedDialogType.hpp` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin keyboard_button_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/keyboard_button_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe. No `--check`
// case: the only CHECKs are the unreachable `unique_ptr` null guards, and the
// response-style probe exits 3 from the panic hook used for the unmeasured
// administrator-rights wires.

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_inline_keyboard_button.rs"]
mod telegram_inline_keyboard_button;

#[allow(dead_code)]
#[path = "../telegram_keyboard_button.rs"]
mod telegram_keyboard_button;

use script_tokens::{split_tokens, trim_line};
use telegram_inline_keyboard_button::KeyboardButtonStyle;
use telegram_keyboard_button::{KeyboardButton, RequestedDialogType, CURRENT_VERSION};
use tl_binary::{TlReader, TlWriter};

fn hex_bytes(bytes: &[u8]) -> String {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        out.push(DIGITS[(byte >> 4) as usize] as char);
        out.push(DIGITS[(byte & 15) as usize] as char);
    }
    out
}

fn decode_hex(token: &[u8]) -> Vec<u8> {
    if token == b"-" {
        return Vec::new();
    }
    if token.len() % 2 != 0 {
        eprintln!("odd-length hex token");
        std::process::exit(2);
    }
    let mut out = Vec::with_capacity(token.len() / 2);
    for pair in token.chunks(2) {
        let text = std::str::from_utf8(pair).unwrap();
        out.push(u8::from_str_radix(text, 16).unwrap_or_else(|_| {
            eprintln!("bad hex digit");
            std::process::exit(2);
        }));
    }
    out
}

fn parse_i64(token: &[u8]) -> i64 {
    std::str::from_utf8(token)
        .unwrap_or_else(|_| panic!("bad integer token"))
        .parse()
        .unwrap_or_else(|_| panic!("bad integer token"))
}

fn parse_i32(token: &[u8]) -> i32 {
    parse_i64(token) as i32
}

fn build(tokens: &[&[u8]]) -> KeyboardButton {
    assert!(tokens.len() == 13, "st wants 12 arguments");
    let bools = tokens[10];
    assert!(bools.len() == 10, "expected 10 bools");
    let bit = |index: usize| bools[index] == b'1';
    let requested_dialog_type = if parse_i32(tokens[6]) != 0 {
        Some(RequestedDialogType {
            type_: parse_i32(tokens[7]),
            button_id: parse_i32(tokens[8]),
            max_quantity: parse_i32(tokens[9]),
            restrict_is_bot: bit(0),
            is_bot: bit(1),
            restrict_is_premium: bit(2),
            is_premium: bit(3),
            restrict_is_forum: bit(4),
            is_forum: bit(5),
            bot_is_participant: bit(6),
            restrict_has_username: bit(7),
            has_username: bit(8),
            is_created: bit(9),
            ..Default::default()
        })
    } else {
        None
    };
    let mut button = KeyboardButton {
        type_: parse_i32(tokens[1]),
        text: decode_hex(tokens[2]),
        url: decode_hex(tokens[3]),
        style: KeyboardButtonStyle { type_: parse_i32(tokens[4]), icon_custom_emoji_id: parse_i64(tokens[5]) },
        requested_dialog_type,
    };
    if let Some(requested) = &mut button.requested_dialog_type {
        requested.suggested_name = decode_hex(tokens[11]);
        requested.suggested_username = decode_hex(tokens[12]);
    }
    button
}

fn parse_and_print(raw: &[u8], version: i32) {
    let mut reader = TlReader::new(raw);
    let button = KeyboardButton::parse(&mut reader, version);
    reader.fetch_end();
    let mut writer = TlWriter::new();
    button.store(&mut writer);
    let restore = writer.into_bytes();
    let error_pos = match reader.error_pos() {
        Some(pos) => pos as i64,
        None => -1,
    };
    println!(
        "p ok={} errpos={} left={} restore={}",
        reader.ok() as u8,
        error_pos,
        reader.left_len(),
        hex_bytes(&restore)
    );
}

fn main() {
    std::panic::set_hook(Box::new(|info| {
        eprintln!("{info}");
        std::process::exit(3);
    }));
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: keyboard_button_probe <script.txt>");
        std::process::exit(2);
    }
    let script = std::fs::read(&args[1]).expect("cannot read script");
    for raw_line in script.split(|c| *c == b'\n') {
        let line = trim_line(raw_line);
        if line.is_empty() || line[0] == b'#' {
            continue;
        }
        let tokens = split_tokens(line);
        match tokens[0] {
            b"st" => {
                let button = build(&tokens);
                let mut writer = TlWriter::new();
                button.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"p" => parse_and_print(&decode_hex(tokens[1]), CURRENT_VERSION),
            b"pv" => parse_and_print(&decode_hex(tokens[2]), parse_i32(tokens[1])),
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}