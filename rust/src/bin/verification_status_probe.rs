// (Unofficial) Rust side of the `verification_status` lane; the oracle is
// `tools/fixtures/verification_status_probe.cpp` over the real
// `td/telegram/VerificationStatus.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin verification_status_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/verification_status_probe.exe <script.txt>
//
// Measured behaviour this side reproduces:
//   * the null arm is exactly "the three flags are false and the custom emoji
//     id is zero"; `CustomEmojiId::is_valid()` is `id != 0`, so a negative id
//     is present and the object is returned with that id stored unchanged;
//   * the returned object carries the four arguments in declaration order,
//     without normalisation.

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{split_tokens, trim_line};

// td/generate/auto/td/telegram/td_api.h: verificationStatus::ID = 988193164.
const VERIFICATION_STATUS_ID: i32 = 988193164;

/// `td_api::verificationStatus` field set, in declaration order.
#[derive(Clone, Copy)]
struct VerificationStatus {
    is_verified: bool,
    is_scam: bool,
    is_fake: bool,
    bot_verification_icon_custom_emoji_id: i64,
}

/// `CustomEmojiId::is_valid()`: `id != 0`, so negative ids are valid too.
fn custom_emoji_is_valid(custom_emoji_id: i64) -> bool {
    custom_emoji_id != 0
}

/// `get_verification_status_object(Td *td, ...)`: `td` is unused in the face,
/// so there is no counterpart here.
fn get_verification_status_object(
    is_verified: bool,
    is_scam: bool,
    is_fake: bool,
    bot_verification_custom_emoji_id: i64,
) -> Option<VerificationStatus> {
    if !is_verified
        && !is_scam
        && !is_fake
        && !custom_emoji_is_valid(bot_verification_custom_emoji_id)
    {
        return None;
    }
    Some(VerificationStatus {
        is_verified,
        is_scam,
        is_fake,
        bot_verification_icon_custom_emoji_id: bot_verification_custom_emoji_id,
    })
}

fn parse_i64(token: &[u8]) -> i64 {
    std::str::from_utf8(token).unwrap().parse().unwrap()
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: verification_status_probe <script.txt>");
        std::process::exit(2);
    }
    let mut out = std::io::stdout();

    let script = std::fs::read(&args[1]).expect("cannot read script");
    for raw_line in script.split(|c| *c == b'\n') {
        let line = trim_line(raw_line);
        if line.is_empty() || line[0] == b'#' {
            continue;
        }
        let tokens = split_tokens(line);
        match tokens[0] {
            b"vs" => {
                if tokens.len() != 5 {
                    eprintln!("bad command");
                    std::process::exit(2);
                }
                let is_verified = tokens[1] == b"1";
                let is_scam = tokens[2] == b"1";
                let is_fake = tokens[3] == b"1";
                let emoji = parse_i64(tokens[4]);
                let object =
                    get_verification_status_object(is_verified, is_scam, is_fake, emoji);
                let _ = write!(
                    out,
                    "vs v={} s={} f={} emoji={}",
                    is_verified as u8, is_scam as u8, is_fake as u8, emoji
                );
                match object {
                    None => {
                        let _ = writeln!(out, " obj=null");
                    }
                    Some(status) => {
                        // `VerificationStatus` has no per-instance id; the
                        // class id is a constant of the generated type.
                        let _ = writeln!(
                            out,
                            " obj={} outv={} outs={} outf={} custom={}",
                            VERIFICATION_STATUS_ID,
                            status.is_verified as u8,
                            status.is_scam as u8,
                            status.is_fake as u8,
                            status.bot_verification_icon_custom_emoji_id
                        );
                    }
                }
            }
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }
    out.flush().unwrap();
}