// (Unofficial) Rust side of the `star_gift_background` lane; the oracle is
// `tools/fixtures/star_gift_background_probe.cpp` over the real
// `td/telegram/StarGiftBackground.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin star_gift_background_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/star_gift_background_probe.exe <script.txt>
//
// Measured behaviour this side reproduces:
//   1. the constructor copies `center_color_` / `edge_color_` / `text_color_`
//      verbatim into three `int32` fields -- no clamping, no range check, so
//      `-1`, `INT32_MIN`/`INT32_MAX` and values above `0xFFFFFF` survive;
//   2. `get_gift_background_object()` builds `td_api::giftBackground` from the
//      same three values in the same order;
//   3. `operator==` compares the three fields (and `operator!=` negates it);
//   4. `operator<<` prints `GiftBackground[<center>/<edge>/<text>]` in decimal.

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{split_tokens, trim_line};

// td/generate/auto/td/telegram/td_api.h:
//   giftBackground::ID = 269232091
const GIFT_BACKGROUND_ID: i32 = 269232091;

/// `td::StarGiftBackground`: three `int32` colors with no invariants.
#[derive(Clone, Copy, Default)]
struct StarGiftBackground {
    center_color: i32,
    edge_color: i32,
    text_color: i32,
}

impl StarGiftBackground {
    /// `StarGiftBackground(const telegram_api::object_ptr<telegram_api::starGiftBackground> &)`:
    /// a straight, unvalidated copy of the three colors.
    fn from_api(center_color: i32, edge_color: i32, text_color: i32) -> StarGiftBackground {
        StarGiftBackground {
            center_color,
            edge_color,
            text_color,
        }
    }

    /// `get_gift_background_object()`: `td_api::giftBackground(center, edge, text)`.
    fn gift_background_object(self) -> (i32, i32, i32, i32) {
        (GIFT_BACKGROUND_ID, self.center_color, self.edge_color, self.text_color)
    }

    /// `operator<<`.
    fn print(self) -> String {
        format!(
            "GiftBackground[{}/{}/{}]",
            self.center_color, self.edge_color, self.text_color
        )
    }
}

/// `operator==`: the three fields, nothing else; `operator!=` negates it.
impl PartialEq for StarGiftBackground {
    fn eq(&self, other: &StarGiftBackground) -> bool {
        self.center_color == other.center_color
            && self.edge_color == other.edge_color
            && self.text_color == other.text_color
    }
}

impl Eq for StarGiftBackground {}

fn parse_i32(token: &[u8]) -> i32 {
    std::str::from_utf8(token).unwrap().parse().unwrap()
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let mut out = std::io::stdout();
    if args.len() != 2 {
        eprintln!("usage: star_gift_background_probe <script.txt>");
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
            b"sgb" => {
                let center_color = parse_i32(tokens[1]);
                let edge_color = parse_i32(tokens[2]);
                let text_color = parse_i32(tokens[3]);
                let background = StarGiftBackground::from_api(center_color, edge_color, text_color);
                let (object_id, object_center, object_edge, object_text) = background.gift_background_object();
                let _ = writeln!(
                    out,
                    "sgb c={} e={} t={} print={} obj={} oc={} oe={} ot={}",
                    center_color,
                    edge_color,
                    text_color,
                    background.print(),
                    object_id,
                    object_center,
                    object_edge,
                    object_text
                );
            }
            b"cmp" => {
                let lhs = StarGiftBackground::from_api(parse_i32(tokens[1]), parse_i32(tokens[2]), parse_i32(tokens[3]));
                let rhs = StarGiftBackground::from_api(parse_i32(tokens[4]), parse_i32(tokens[5]), parse_i32(tokens[6]));
                let _ = writeln!(out, "cmp eq={} ne={}", (lhs == rhs) as u8, (lhs != rhs) as u8);
            }
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }
    out.flush().unwrap();
}