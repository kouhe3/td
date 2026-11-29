// (Unofficial) Rust side of the `sticker_type` lane; the oracle is
// `tools/fixtures/sticker_type_probe.cpp` over the real
// `td/telegram/StickerType.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin sticker_type_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/sticker_type_probe.exe <script.txt>
//        ... --check obj_oor | print_oor | api_forged
//
// Measured behaviour this side reproduces:
//   * `get_sticker_type(is_mask, is_custom_emoji)` tests is_custom_emoji
//     first, so (1, 1) is CustomEmoji and the mask flag is ignored;
//   * the td_api overload's nullptr arm is Regular and its three arms are the
//     td_api class ids below;
//   * an out-of-range StickerType hits `UNREACHABLE` in
//     get_sticker_type_object and in operator<<, while a forged td_api object
//     (a stickerFormatWebp vtable behind an object_ptr<StickerType>, so
//     get_id() returns -2123043040) hits the td_api overload's `default:`.
//     The release profile is `panic = "abort"`, so each one is a hard exit
//     after the flushed `before` line, like the C++ CHECK/UNREACHABLE.

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{split_tokens, trim_line};

// td/generate/auto/td/telegram/td_api.h:
//   stickerTypeRegular::ID     = 56345973
//   stickerTypeMask::ID        = -1765394796
//   stickerTypeCustomEmoji::ID = -120752249
// and, for the forged check case, stickerFormatWebp::ID = -2123043040.
const STICKER_TYPE_REGULAR_ID: i32 = 56345973;
const STICKER_TYPE_MASK_ID: i32 = -1765394796;
const STICKER_TYPE_CUSTOM_EMOJI_ID: i32 = -120752249;
const STICKER_FORMAT_WEBP_ID: i32 = -2123043040;

/// `td::StickerType`: `enum class StickerType : int32 { Regular, Mask, CustomEmoji }`.
/// Kept as a raw int so a 3 can exist and hit each function's `UNREACHABLE`
/// arm, exactly like `static_cast<StickerType>(3)` does in C++.
#[derive(Clone, Copy)]
struct StickerType(i32);

impl StickerType {
    const REGULAR: StickerType = StickerType(0);
    const MASK: StickerType = StickerType(1);
    const CUSTOM_EMOJI: StickerType = StickerType(2);

    /// `get_sticker_type_object`: the td_api class, by its `ID`.
    fn object_id(self) -> i32 {
        match self.0 {
            0 => STICKER_TYPE_REGULAR_ID,
            1 => STICKER_TYPE_MASK_ID,
            2 => STICKER_TYPE_CUSTOM_EMOJI_ID,
            other => panic!("get_sticker_type_object({}): UNREACHABLE", other),
        }
    }

    /// `operator<<`.
    fn print(self) -> &'static str {
        match self.0 {
            0 => "Regular",
            1 => "Mask",
            2 => "CustomEmoji",
            other => panic!("operator<<(StickerType {}): UNREACHABLE", other),
        }
    }
}

/// `get_sticker_type(bool is_mask, bool is_custom_emoji)`: custom emoji first.
fn from_flags(is_mask: bool, is_custom_emoji: bool) -> StickerType {
    if is_custom_emoji {
        return StickerType::CUSTOM_EMOJI;
    }
    if is_mask {
        return StickerType::MASK;
    }
    StickerType::REGULAR
}

/// `get_sticker_type(const object_ptr<StickerType> &)`: nullptr is Regular,
/// otherwise the switch is over `type->get_id()`.
fn from_td_api(object: Option<i32>) -> StickerType {
    let Some(id) = object else {
        return StickerType::REGULAR;
    };
    match id {
        STICKER_TYPE_REGULAR_ID => StickerType::REGULAR,
        STICKER_TYPE_MASK_ID => StickerType::MASK,
        STICKER_TYPE_CUSTOM_EMOJI_ID => StickerType::CUSTOM_EMOJI,
        other => panic!("get_sticker_type(id {}): UNREACHABLE", other),
    }
}

/// The three td_api classes (as their `get_id()`) and nullptr.
fn make_type_object(token: &[u8]) -> Option<i32> {
    match token {
        b"0" => Some(STICKER_TYPE_REGULAR_ID),
        b"1" => Some(STICKER_TYPE_MASK_ID),
        b"2" => Some(STICKER_TYPE_CUSTOM_EMOJI_ID),
        b"null" => None,
        other => panic!("bad api token {}", String::from_utf8_lossy(other)),
    }
}

fn parse_i32(token: &[u8]) -> i32 {
    std::str::from_utf8(token).unwrap().parse().unwrap()
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let mut out = std::io::stdout();
    if args.len() == 3 && args[1] == "--check" {
        let _ = writeln!(out, "before");
        out.flush().unwrap();
        match args[2].as_str() {
            "obj_oor" => {
                let _ = writeln!(out, "after={}", StickerType(3).object_id());
            }
            "print_oor" => {
                let _ = writeln!(out, "after={}", StickerType(3).print());
            }
            "api_forged" => {
                // `get_sticker_type` over an object_ptr<StickerType> that
                // really holds a td_api::stickerFormatWebp -> default arm.
                let _ = writeln!(out, "after={}", from_td_api(Some(STICKER_FORMAT_WEBP_ID)).0);
            }
            other => {
                eprintln!("unknown check case {}", other);
                std::process::exit(2);
            }
        }
        out.flush().unwrap();
        return;
    }
    if args.len() != 2 {
        eprintln!("usage: sticker_type_probe <script.txt>");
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
            b"pair" => {
                let is_mask = tokens[1] == b"1";
                let is_custom_emoji = tokens[2] == b"1";
                let sticker_type = from_flags(is_mask, is_custom_emoji);
                let _ = writeln!(
                    out,
                    "pair mask={} custom={} type={}",
                    is_mask as u8, is_custom_emoji as u8, sticker_type.0
                );
            }
            b"api" => {
                let object = make_type_object(tokens[1]);
                let _ = writeln!(out, "api type={}", from_td_api(object).0);
            }
            b"obj" => {
                let sticker_type = StickerType(parse_i32(tokens[1]));
                let _ = writeln!(
                    out,
                    "obj type={} id={}",
                    sticker_type.0,
                    sticker_type.object_id()
                );
            }
            b"print" => {
                let _ = writeln!(out, "print={}", StickerType(parse_i32(tokens[1])).print());
            }
            b"rt" => {
                let sticker_type = StickerType(parse_i32(tokens[1]));
                let back = from_td_api(Some(sticker_type.object_id()));
                let _ = writeln!(out, "rt type={} back={}", sticker_type.0, back.0);
            }
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }
    out.flush().unwrap();
}