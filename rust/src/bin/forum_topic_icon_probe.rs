// (Unofficial) Rust side of the `forum_topic_icon` lane; the oracle is
// `tools/fixtures/forum_topic_icon_probe.cpp` over the real
// `td/telegram/ForumTopicIcon.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin forum_topic_icon_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/forum_topic_icon_probe.exe <script.txt>
//
// Rules this side reproduces (docs/facts.md F399):
//   * the constructor masks the color with `0xFFFFFF` (a negative color becomes
//     `16777215`, `0x1000000` becomes 0);
//   * `edit_custom_emoji_id` returns whether the identifier actually changed, so
//     the second call with the same value returns 0;
//   * the print appends ` and custom emoji <n>` only when the id is not 0, and
//     prints it unmasked (`-5` stays `-5`);
//   * the default color is `0x6FB9F0` and the object class id is -818765421.

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{split_tokens, trim_line};

const FORUM_TOPIC_ICON_ID: i32 = -818765421;
const COLOR_MASK: i32 = 0xFFFFFF;

/// `td::ForumTopicIcon`.
#[derive(Clone, Copy, PartialEq, Eq)]
struct ForumTopicIcon {
    color: i32,
    custom_emoji_id: i64,
}

impl ForumTopicIcon {
    fn new(color: i32, custom_emoji_id: i64) -> ForumTopicIcon {
        ForumTopicIcon {
            color: color & COLOR_MASK,
            custom_emoji_id,
        }
    }

    /// Returns whether the identifier actually changed.
    fn edit_custom_emoji_id(&mut self, custom_emoji_id: i64) -> bool {
        if self.custom_emoji_id != custom_emoji_id {
            self.custom_emoji_id = custom_emoji_id;
            true
        } else {
            false
        }
    }

    /// `operator<<`: the emoji is appended only when it is valid (non-zero).
    fn print(self) -> String {
        let mut text = format!("icon color {}", self.color);
        if self.custom_emoji_id != 0 {
            text.push_str(&format!(" and custom emoji {}", self.custom_emoji_id));
        }
        text
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let mut out = std::io::stdout();
    if args.len() != 2 {
        eprintln!("usage: forum_topic_icon_probe <script.txt>");
        std::process::exit(2);
    }

    let script = std::fs::read(&args[1]).expect("cannot read script");
    for raw_line in script.split(|c| *c == b'\n') {
        let line = trim_line(raw_line);
        if line.is_empty() || line[0] == b'#' {
            continue;
        }
        let tokens = split_tokens(line);
        let text = |token: &[u8]| std::str::from_utf8(token).unwrap().to_string();
        let number32 = |token: &[u8]| -> i32 { text(token).parse().unwrap() };
        let number64 = |token: &[u8]| -> i64 { text(token).parse().unwrap() };
        match tokens[0] {
            b"icon" => {
                let icon = ForumTopicIcon::new(number32(tokens[1]), number64(tokens[2]));
                let _ = writeln!(
                    out,
                    "icon color={} emoji={} print={}",
                    icon.color,
                    icon.custom_emoji_id,
                    icon.print()
                );
            }
            b"edit" => {
                let mut icon = ForumTopicIcon::new(number32(tokens[1]), number64(tokens[2]));
                let new_emoji = number64(tokens[3]);
                let times = number32(tokens[4]);
                let mut steps = String::new();
                for index in 0..times {
                    steps.push_str(&format!(" step{}={}", index, icon.edit_custom_emoji_id(new_emoji) as u8));
                }
                let _ = writeln!(
                    out,
                    "edit color={}{} final={} print={}",
                    icon.color,
                    steps,
                    icon.custom_emoji_id,
                    icon.print()
                );
            }
            b"eq" => {
                let left = ForumTopicIcon::new(number32(tokens[1]), number64(tokens[2]));
                let right = ForumTopicIcon::new(number32(tokens[3]), number64(tokens[4]));
                let _ = writeln!(out, "eq={} ne={}", (left == right) as u8, (left != right) as u8);
            }
            b"obj" => {
                let icon = ForumTopicIcon::new(number32(tokens[1]), number64(tokens[2]));
                let _ = writeln!(
                    out,
                    "obj id={} color={} emoji={}",
                    FORUM_TOPIC_ICON_ID, icon.color, icon.custom_emoji_id
                );
            }
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}