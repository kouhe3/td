// (Unofficial) Rust side of the `peer_color` lane; the oracle is
// `tools/fixtures/peer_color_probe.cpp` over the real
// `td/telegram/PeerColor.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin peer_color_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/peer_color_probe.exe <script.txt>
//
// Measured behaviour this side reproduces -- the constructor has five paths:
//   1. nullptr                       -> both ids keep their defaults (-1 / 0);
//   2. the TL object's get_id() is not `peerColor::ID` (the second subclass is
//      `peerColorCollectible`) -> LOG(ERROR), both ids keep their defaults;
//   3. `COLOR_MASK` clear in flags_  -> `color_` is ignored entirely;
//   4. `COLOR_MASK` set -> `AccentColorId(color_)`, whose `is_valid()` is only
//      `id >= 0` (NO upper bound): a negative color is logged and reset to the
//      default, INT32_MAX stays valid;
//   5. `background_emoji_id_ != 0` -> `CustomEmojiId(background_emoji_id_)`,
//      whose `is_valid()` is `id != 0`, so a negative emoji id is valid; the
//      inner invalid arm is unreachable behind the != 0 guard but is mirrored
//      literally.
//
// The `LOG(ERROR)` text goes to stderr and is not part of the criteria.

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{split_tokens, trim_line};

// td/generate/auto/td/telegram/telegram_api.h:
//   peerColor::ID               = -1253352753
//   peerColorCollectible::ID    = -1178573926
//   peerColor::COLOR_MASK       = 1
const PEER_COLOR_ID: i32 = -1253352753;
const PEER_COLOR_COLLECTIBLE_ID: i32 = -1178573926;
const COLOR_MASK: i32 = 1;

/// `td::AccentColorId`: `int32 id = -1;`, `is_valid()` is `id >= 0`.
#[derive(Clone, Copy)]
struct AccentColorId(i32);

impl Default for AccentColorId {
    fn default() -> Self {
        AccentColorId(-1)
    }
}

impl AccentColorId {
    fn is_valid(self) -> bool {
        self.0 >= 0
    }

    fn get(self) -> i32 {
        self.0
    }
}

/// `td::CustomEmojiId`: `int64 id = 0;`, `is_valid()` is `id != 0`.
#[derive(Clone, Copy)]
struct CustomEmojiId(i64);

impl Default for CustomEmojiId {
    fn default() -> Self {
        CustomEmojiId(0)
    }
}

impl CustomEmojiId {
    fn is_valid(self) -> bool {
        self.0 != 0
    }

    fn get(self) -> i64 {
        self.0
    }
}

/// `td::PeerColor`: the two ids, both default-constructed by the constructor.
#[derive(Default, Clone, Copy)]
struct PeerColor {
    accent_color_id: AccentColorId,
    background_custom_emoji_id: CustomEmojiId,
}

/// A `telegram_api::object_ptr<telegram_api::PeerColor>`: the ptr, or an
/// object whose `get_id()` is `id` (the base class has two subclasses).
enum ApiPeerColor {
    Null,
    Object {
        id: i32,
        flags: i32,
        color: i32,
        background_emoji_id: i64,
    },
}

impl PeerColor {
    /// `PeerColor(const telegram_api::object_ptr<telegram_api::PeerColor> &)`.
    fn from_api(peer_color_ptr: &ApiPeerColor) -> PeerColor {
        let mut result = PeerColor::default();
        let (id, flags, color, background_emoji_id) = match peer_color_ptr {
            ApiPeerColor::Null => return result,
            ApiPeerColor::Object {
                id,
                flags,
                color,
                background_emoji_id,
            } => (*id, *flags, *color, *background_emoji_id),
        };
        if id != PEER_COLOR_ID {
            // LOG(ERROR) << "Receive " << to_string(peer_color_ptr);
            eprintln!("Receive peer color object with id {id}");
            return result;
        }
        if flags & COLOR_MASK != 0 {
            result.accent_color_id = AccentColorId(color);
            if !result.accent_color_id.is_valid() {
                // LOG(ERROR) << "Receive " << to_string(peer_color_ptr);
                eprintln!("Receive peerColor {{flags = {flags}, color = {color}}}");
                result.accent_color_id = AccentColorId::default();
            }
        }
        if background_emoji_id != 0 {
            result.background_custom_emoji_id = CustomEmojiId(background_emoji_id);
            if !result.background_custom_emoji_id.is_valid() {
                // LOG(ERROR) << "Receive " << to_string(peer_color_ptr);
                eprintln!("Receive peerColor {{ background_emoji_id = {background_emoji_id} }}");
                result.background_custom_emoji_id = CustomEmojiId::default();
            }
        }
        result
    }
}

fn parse_i64(token: &[u8]) -> i64 {
    std::str::from_utf8(token).unwrap().parse().unwrap()
}

fn parse_i32(token: &[u8]) -> i32 {
    std::str::from_utf8(token).unwrap().parse().unwrap()
}

fn print_ids(out: &mut std::io::Stdout, peer_color: &PeerColor) {
    let _ = write!(
        out,
        "accent={} accentvalid={} emojiout={} emojioutvalid={}",
        peer_color.accent_color_id.get(),
        peer_color.accent_color_id.is_valid() as u8,
        peer_color.background_custom_emoji_id.get(),
        peer_color.background_custom_emoji_id.is_valid() as u8
    );
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let mut out = std::io::stdout();
    if args.len() != 2 {
        eprintln!("usage: peer_color_probe <script.txt>");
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
            b"pc" => {
                let flags = parse_i32(tokens[1]);
                let color = parse_i32(tokens[2]);
                let background_emoji_id = parse_i64(tokens[3]);
                let ptr = ApiPeerColor::Object {
                    id: PEER_COLOR_ID,
                    flags,
                    color,
                    background_emoji_id,
                };
                let peer_color = PeerColor::from_api(&ptr);
                let _ = write!(out, "pc flags={flags} color={color} emoji={background_emoji_id} ");
                print_ids(&mut out, &peer_color);
                let _ = writeln!(out);
            }
            b"pcnull" => {
                let peer_color = PeerColor::from_api(&ApiPeerColor::Null);
                let _ = write!(out, "pcnull ");
                print_ids(&mut out, &peer_color);
                let _ = writeln!(out);
            }
            b"pccollectible" => {
                // The second subclass of telegram_api::PeerColor: get_id() is
                // peerColorCollectible::ID, so the ctor logs and returns the
                // defaults without touching any field of the collectible.
                let ptr = ApiPeerColor::Object {
                    id: PEER_COLOR_COLLECTIBLE_ID,
                    flags: 0,
                    color: 0,
                    background_emoji_id: 0,
                };
                let peer_color = PeerColor::from_api(&ptr);
                let _ = write!(out, "pccollectible ");
                print_ids(&mut out, &peer_color);
                let _ = writeln!(out);
            }
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }
    out.flush().unwrap();
}