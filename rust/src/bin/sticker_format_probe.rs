// (Unofficial) Rust side of the `sticker_format` lane; the oracle is
// `tools/fixtures/sticker_format_probe.cpp` over the real
// `td/telegram/StickerFormat.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin sticker_format_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/sticker_format_probe.exe <script.txt>
//        ... --check obj_oor | mime_oor | ext_oor | photo_oor | anim_oor |
//            vec_oor | size_oor | print_oor | fromapi_forged
//
// Rules this side reproduces (docs/facts.md F302/F303):
//   * `get_sticker_format_extension` yields the dotted `.webp`/`.tgs`/`.webm`
//     while `get_sticker_format_by_extension` accepts only the dot-less forms,
//     so `rt` is `Unknown` for every format;
//   * `get_sticker_format_object(Unknown)` is the Webp class (its id), and
//     Unknown's mime and PhotoFormat fold onto Webp too;
//   * an out-of-range value hits `UNREACHABLE` in each of the eight mapping
//     functions, and a forged td_api object (a `stickerTypeMask` vtable behind
//     an `object_ptr<StickerFormat>`) hits it in `get_sticker_format`.

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{hex_digit, split_tokens, trim_line};

const STICKER_FORMAT_WEBP_ID: i32 = -2123043040;
const STICKER_FORMAT_TGS_ID: i32 = 1614588662;
const STICKER_FORMAT_WEBM_ID: i32 = -2070162097;

/// `td::StickerFormat`: `enum class StickerFormat : int32 { Unknown, Webp, Tgs, Webm }`.
/// Kept as a raw int so a 4 can exist and hit each function's `UNREACHABLE`
/// arm, exactly like `static_cast<StickerFormat>(4)` does in C++.
#[derive(Clone, Copy)]
struct StickerFormat(i32);

impl StickerFormat {
    const UNKNOWN: StickerFormat = StickerFormat(0);
    const WEBP: StickerFormat = StickerFormat(1);
    const TGS: StickerFormat = StickerFormat(2);
    const WEBM: StickerFormat = StickerFormat(3);

    /// `get_sticker_format_object`: Unknown logs and returns `stickerFormatWebp`.
    fn object_id(self) -> i32 {
        match self.0 {
            0 => STICKER_FORMAT_WEBP_ID,
            1 => STICKER_FORMAT_WEBP_ID,
            2 => STICKER_FORMAT_TGS_ID,
            3 => STICKER_FORMAT_WEBM_ID,
            other => panic!("get_sticker_format_object({}): UNREACHABLE", other),
        }
    }

    fn mime(self) -> &'static str {
        match self.0 {
            0 | 1 => "image/webp",
            2 => "application/x-tgsticker",
            3 => "video/webm",
            other => panic!("get_sticker_format_mime_type({}): UNREACHABLE", other),
        }
    }

    /// `get_sticker_format_extension`: WITH the leading dot, Unknown empty.
    fn extension(self) -> &'static [u8] {
        match self.0 {
            0 => b"",
            1 => b".webp",
            2 => b".tgs",
            3 => b".webm",
            other => panic!("get_sticker_format_extension({}): UNREACHABLE", other),
        }
    }

    fn photo_format(self) -> i32 {
        match self.0 {
            0 | 1 => 2, // PhotoFormat::Webp
            2 => 4,     // PhotoFormat::Tgs
            3 => 6,     // PhotoFormat::Webm
            other => panic!("get_sticker_format_photo_format({}): UNREACHABLE", other),
        }
    }

    fn animated(self) -> bool {
        match self.0 {
            0 | 1 => false,
            2 | 3 => true,
            other => panic!("is_sticker_format_animated({}): UNREACHABLE", other),
        }
    }

    fn vector(self) -> bool {
        match self.0 {
            0 | 1 | 3 => false,
            2 => true,
            other => panic!("is_sticker_format_vector({}): UNREACHABLE", other),
        }
    }

    fn print(self) -> &'static str {
        match self.0 {
            0 => "unknown",
            1 => "WEBP",
            2 => "TGS",
            3 => "WEBM",
            other => panic!("operator<<(StickerFormat {}): UNREACHABLE", other),
        }
    }

    fn max_file_size(self, sticker_type: i32, for_thumbnail: bool) -> i64 {
        let is_custom_emoji = sticker_type == 2; // StickerType::CustomEmoji
        match self.0 {
            0 | 1 => {
                if for_thumbnail {
                    1 << 17
                } else if is_custom_emoji {
                    1 << 17
                } else {
                    1 << 19
                }
            }
            2 => {
                if for_thumbnail {
                    1 << 15
                } else {
                    1 << 16
                }
            }
            3 => {
                if for_thumbnail {
                    1 << 15
                } else if is_custom_emoji {
                    1 << 16
                } else {
                    1 << 18
                }
            }
            other => panic!(
                "get_max_sticker_file_size({}, {}, {}): UNREACHABLE",
                other, sticker_type, for_thumbnail
            ),
        }
    }
}

/// `get_sticker_format_by_mime_type`: exact byte match, no folding.
fn from_mime_type(mime: &[u8]) -> StickerFormat {
    if mime == b"application/x-tgsticker" {
        StickerFormat::TGS
    } else if mime == b"image/webp" {
        StickerFormat::WEBP
    } else if mime == b"video/webm" {
        StickerFormat::WEBM
    } else {
        StickerFormat::UNKNOWN
    }
}

/// `get_sticker_format_by_extension`: the dot-less names only.
fn from_extension(extension: &[u8]) -> StickerFormat {
    if extension == b"tgs" {
        StickerFormat::TGS
    } else if extension == b"webp" {
        StickerFormat::WEBP
    } else if extension == b"webm" {
        StickerFormat::WEBM
    } else {
        StickerFormat::UNKNOWN
    }
}

/// `get_sticker_format` over the three td_api classes (by index) and nullptr.
fn from_td_api(token: &[u8]) -> StickerFormat {
    match token {
        b"0" => StickerFormat::WEBP,
        b"1" => StickerFormat::TGS,
        b"2" => StickerFormat::WEBM,
        b"null" => StickerFormat::UNKNOWN,
        other => panic!("bad fromapi token {}", String::from_utf8_lossy(other)),
    }
}

fn parse_i32(token: &[u8]) -> i32 {
    std::str::from_utf8(token).unwrap().parse().unwrap()
}

fn parse_hex(token: &[u8]) -> Vec<u8> {
    if token == b"-" {
        return Vec::new();
    }
    assert!(token.len() % 2 == 0, "bad hex");
    let mut out = Vec::with_capacity(token.len() / 2);
    for pair in token.chunks(2) {
        let hi = hex_digit(pair[0]).expect("bad hex digit");
        let lo = hex_digit(pair[1]).expect("bad hex digit");
        out.push((hi << 4) | lo);
    }
    out
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let mut out = std::io::stdout();
    if args.len() == 3 && args[1] == "--check" {
        let _ = writeln!(out, "before");
        out.flush().unwrap();
        match args[2].as_str() {
            "obj_oor" => {
                let _ = writeln!(out, "after={}", StickerFormat(4).object_id());
            }
            "mime_oor" => {
                let _ = writeln!(out, "after={}", StickerFormat(4).mime());
            }
            "ext_oor" => {
                let ext = StickerFormat(4).extension();
                let _ = writeln!(out, "after={}", String::from_utf8_lossy(ext));
            }
            "photo_oor" => {
                let _ = writeln!(out, "after={}", StickerFormat(4).photo_format());
            }
            "anim_oor" => {
                let _ = writeln!(out, "after={}", StickerFormat(4).animated() as u8);
            }
            "vec_oor" => {
                let _ = writeln!(out, "after={}", StickerFormat(4).vector() as u8);
            }
            "size_oor" => {
                let _ = writeln!(out, "after={}", StickerFormat(4).max_file_size(0, false));
            }
            "print_oor" => {
                let _ = writeln!(out, "after={}", StickerFormat(4).print());
            }
            "fromapi_forged" => {
                // `get_sticker_format` over an object_ptr<StickerFormat> that
                // really holds a td_api::stickerTypeMask -> default arm.
                panic!("get_sticker_format(forged stickerTypeMask): UNREACHABLE");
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
        eprintln!("usage: sticker_format_probe <script.txt>");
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
            b"fmt" => {
                let format = StickerFormat(parse_i32(tokens[1]));
                let extension = format.extension();
                let ext = std::str::from_utf8(extension).unwrap();
                let _ = writeln!(
                    out,
                    "fmt={} objid={} mime={} ext={} extlen={} photo={} anim={} vec={} print={}",
                    format.0,
                    format.object_id(),
                    format.mime(),
                    ext,
                    extension.len(),
                    format.photo_format(),
                    format.animated() as u8,
                    format.vector() as u8,
                    format.print()
                );
            }
            b"mimehex" => {
                let bytes = parse_hex(tokens[1]);
                let _ = writeln!(out, "mimehex fmt={}", from_mime_type(&bytes).0);
            }
            b"exthex" => {
                let bytes = parse_hex(tokens[1]);
                let _ = writeln!(out, "exthex fmt={}", from_extension(&bytes).0);
            }
            b"fromapi" => {
                let _ = writeln!(out, "fromapi fmt={}", from_td_api(tokens[1]).0);
            }
            b"size" => {
                let format = StickerFormat(parse_i32(tokens[1]));
                let sticker_type = parse_i32(tokens[2]);
                let for_thumbnail = tokens[3] == b"1";
                let _ = writeln!(
                    out,
                    "size fmt={} st={} th={} bytes={}",
                    format.0,
                    sticker_type,
                    for_thumbnail as u8,
                    format.max_file_size(sticker_type, for_thumbnail)
                );
            }
            b"rt" => {
                let format = StickerFormat(parse_i32(tokens[1]));
                let back = from_extension(format.extension());
                let _ = writeln!(out, "rt fmt={} back={}", format.0, back.0);
            }
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}