// (Unofficial) Rust side of the `photo_size_source_wires` lane; the oracle is
// `tools/fixtures/photo_size_source_wires_probe.cpp` over the real
// `td/telegram/PhotoSizeSource.hpp` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin photo_size_source_wires_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/photo_size_source_wires_probe.exe <script.txt>
//        photo_size_source_wires_probe --check store_legacy
//
// Same script language and same stdout bytes as the C++ probe.
//
// Commands:
//   st -                                the default source (-1)
//   st <type> <args...>                 the per-type payload
//   p <wire-hex>                        parse at version Next - 1 (61)
//   pv <version> <wire-hex>             parse at an explicit version
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p version=<v> ok=<0|1> errpos=<n> left=<n> type=<offset> [fields] restore=<hex|->

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_dialog_id.rs"]
mod telegram_dialog_id;

#[allow(dead_code)]
#[path = "../telegram_photo_size_source_wire.rs"]
mod telegram_photo_size_source_wire;

use script_tokens::{split_tokens, trim_line};
use telegram_photo_size_source_wire::PhotoSizeSourceWire;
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

fn want(count: usize, args: &[&[u8]], shape: &str) {
    if args.len() != count {
        eprintln!("st {shape} wants {count} arguments, got {}", args.len());
        std::process::exit(2);
    }
}

fn build_source(type_token: &[u8], args: &[&[u8]]) -> PhotoSizeSourceWire {
    if type_token == b"-" {
        want(0, args, "-");
        return PhotoSizeSourceWire::Default;
    }
    match parse_i32(type_token) {
        0 => {
            want(1, args, "0");
            PhotoSizeSourceWire::Legacy { secret: parse_i64(args[0]) }
        }
        1 => {
            want(2, args, "1");
            PhotoSizeSourceWire::Thumbnail { file_type: parse_i32(args[0]), thumbnail_type: parse_i32(args[1]) }
        }
        2 => {
            want(2, args, "2");
            PhotoSizeSourceWire::DialogPhotoSmall {
                dialog_id: parse_i64(args[0]),
                dialog_access_hash: parse_i64(args[1]),
            }
        }
        3 => {
            want(2, args, "3");
            PhotoSizeSourceWire::DialogPhotoBig {
                dialog_id: parse_i64(args[0]),
                dialog_access_hash: parse_i64(args[1]),
            }
        }
        4 => {
            want(2, args, "4");
            PhotoSizeSourceWire::StickerSetThumbnail {
                sticker_set_id: parse_i64(args[0]),
                sticker_set_access_hash: parse_i64(args[1]),
            }
        }
        5 => {
            want(3, args, "5");
            PhotoSizeSourceWire::FullLegacy {
                volume_id: parse_i64(args[0]),
                secret: parse_i64(args[1]),
                local_id: parse_i32(args[2]),
            }
        }
        6 => {
            want(4, args, "6");
            PhotoSizeSourceWire::DialogPhotoSmallLegacy {
                dialog_id: parse_i64(args[0]),
                dialog_access_hash: parse_i64(args[1]),
                volume_id: parse_i64(args[2]),
                local_id: parse_i32(args[3]),
            }
        }
        7 => {
            want(4, args, "7");
            PhotoSizeSourceWire::DialogPhotoBigLegacy {
                dialog_id: parse_i64(args[0]),
                dialog_access_hash: parse_i64(args[1]),
                volume_id: parse_i64(args[2]),
                local_id: parse_i32(args[3]),
            }
        }
        8 => {
            want(4, args, "8");
            PhotoSizeSourceWire::StickerSetThumbnailLegacy {
                sticker_set_id: parse_i64(args[0]),
                sticker_set_access_hash: parse_i64(args[1]),
                volume_id: parse_i64(args[2]),
                local_id: parse_i32(args[3]),
            }
        }
        9 => {
            want(3, args, "9");
            PhotoSizeSourceWire::StickerSetThumbnailVersion {
                sticker_set_id: parse_i64(args[0]),
                sticker_set_access_hash: parse_i64(args[1]),
                version: parse_i32(args[2]),
            }
        }
        _ => {
            eprintln!("bad source type");
            std::process::exit(2);
        }
    }
}

fn print_source(version: i32, reader: &TlReader, source: &PhotoSizeSourceWire, restore: &str) {
    let error_pos = match reader.error_pos() {
        Some(pos) => pos as i64,
        None => -1,
    };
    print!(
        "p version={} ok={} errpos={} left={} type={}",
        version,
        reader.ok() as u8,
        error_pos,
        reader.left_len(),
        source.offset()
    );
    match source {
        PhotoSizeSourceWire::Default => {}
        PhotoSizeSourceWire::Legacy { secret } => print!(" secret={secret}"),
        PhotoSizeSourceWire::Thumbnail { file_type, thumbnail_type } => {
            print!(" file_type={file_type} thumbnail_type={thumbnail_type}");
        }
        PhotoSizeSourceWire::DialogPhotoSmall { dialog_id, dialog_access_hash }
        | PhotoSizeSourceWire::DialogPhotoBig { dialog_id, dialog_access_hash } => {
            print!(" dialog={dialog_id} access={dialog_access_hash}");
        }
        PhotoSizeSourceWire::StickerSetThumbnail { sticker_set_id, sticker_set_access_hash } => {
            print!(" id={sticker_set_id} access={sticker_set_access_hash}");
        }
        PhotoSizeSourceWire::FullLegacy { volume_id, secret, local_id } => {
            print!(" volume={volume_id} secret={secret} local={local_id}");
        }
        PhotoSizeSourceWire::DialogPhotoSmallLegacy { dialog_id, dialog_access_hash, volume_id, local_id }
        | PhotoSizeSourceWire::DialogPhotoBigLegacy { dialog_id, dialog_access_hash, volume_id, local_id } => {
            print!(" dialog={dialog_id} access={dialog_access_hash} volume={volume_id} local={local_id}");
        }
        PhotoSizeSourceWire::StickerSetThumbnailLegacy {
            sticker_set_id,
            sticker_set_access_hash,
            volume_id,
            local_id,
        } => {
            print!(
                " id={sticker_set_id} access={sticker_set_access_hash} volume={volume_id} local={local_id}"
            );
        }
        PhotoSizeSourceWire::StickerSetThumbnailVersion { sticker_set_id, sticker_set_access_hash, version } => {
            print!(" id={sticker_set_id} access={sticker_set_access_hash} version={version}");
        }
    }
    println!(" restore={restore}");
}

fn parse_and_print(raw: &[u8], version: i32) {
    let mut reader = TlReader::new(raw);
    let source = PhotoSizeSourceWire::parse(&mut reader, version);
    reader.fetch_end();
    let restore = if source.offset() == 0 {
        "-".to_string()
    } else {
        let mut writer = TlWriter::new();
        source.store(&mut writer);
        hex_bytes(&writer.into_bytes())
    };
    print_source(version, &reader, &source, &restore);
}

fn main() {
    std::panic::set_hook(Box::new(|info| {
        eprintln!("{info}");
        std::process::exit(3);
    }));
    let args: Vec<String> = std::env::args().collect();
    if args.len() == 3 && args[1] == "--check" {
        match args[2].as_str() {
            "store_legacy" => {
                let source = PhotoSizeSourceWire::Legacy { secret: 7 };
                println!("before");
                let mut writer = TlWriter::new();
                source.store(&mut writer);
                // Surviving the store means the UNREACHABLE did not fire.
                eprintln!("check store_legacy survived");
                return;
            }
            other => {
                eprintln!("unknown check case {other}");
                std::process::exit(2);
            }
        }
    }
    if args.len() != 2 {
        eprintln!("usage: photo_size_source_wires_probe <script.txt> | --check <case>");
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
                if tokens.len() < 2 {
                    eprintln!("st wants a type");
                    std::process::exit(2);
                }
                let source = build_source(tokens[1], &tokens[2..]);
                let mut writer = TlWriter::new();
                source.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"p" => {
                if tokens.len() != 2 {
                    eprintln!("p wants a wire");
                    std::process::exit(2);
                }
                parse_and_print(&decode_hex(tokens[1]), 61);
            }
            b"pv" => {
                if tokens.len() != 3 {
                    eprintln!("pv wants a version and a wire");
                    std::process::exit(2);
                }
                parse_and_print(&decode_hex(tokens[2]), parse_i32(tokens[1]));
            }
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}
