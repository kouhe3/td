// (Unofficial) Rust side of the `active_story_state` lane; the oracle is
// `tools/fixtures/active_story_state_probe.cpp` over the real
// `td/telegram/ActiveStoryState.{h,cpp}` and `StoryId.h`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin active_story_state_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/active_story_state_probe.exe <script.txt>
//
// Rules this side reproduces (docs/facts.md F402):
//   * the object is null unless the max active id is a server id
//     (`0 < id <= 1999999999`), even for a live story;
//   * a live story wins over unread and read and carries the active id;
//   * `==` compares the ids only in the live case — otherwise it compares just
//     "has unread", so `(5,3)` and `(6,3)` are equal.

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{split_tokens, trim_line};

const MAX_SERVER_STORY_ID: i32 = 1999999999;

/// `td::ActiveStoryState`.
#[derive(Clone, Copy)]
struct ActiveStoryState {
    max_active_story_id: i32,
    max_read_story_id: i32,
    has_live_story: bool,
}

impl ActiveStoryState {
    /// `StoryId::is_server()`: the server ids are `1 ..= MAX_SERVER_STORY_ID`.
    fn is_server(story_id: i32) -> bool {
        story_id > 0 && story_id <= MAX_SERVER_STORY_ID
    }

    /// `has_unread_stories()`: only meaningful when there is no live story.
    fn has_unread_stories(self) -> bool {
        self.max_active_story_id > self.max_read_story_id
    }

    /// `get_active_story_state_object()`: "none", "live", "unread" or "read".
    fn describe(self) -> (&'static str, i32) {
        if !Self::is_server(self.max_active_story_id) {
            return ("none", 0);
        }
        if self.has_live_story {
            return ("live", self.max_active_story_id);
        }
        if self.has_unread_stories() {
            return ("unread", 0);
        }
        ("read", 0)
    }
}

impl PartialEq for ActiveStoryState {
    fn eq(&self, other: &Self) -> bool {
        if self.has_live_story != other.has_live_story {
            return false;
        }
        if self.has_live_story {
            return self.max_active_story_id == other.max_active_story_id;
        }
        self.has_unread_stories() == other.has_unread_stories()
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let mut out = std::io::stdout();
    if args.len() != 2 {
        eprintln!("usage: active_story_state_probe <script.txt>");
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
        let number = |token: &[u8]| -> i32 { text(token).parse().unwrap() };
        let make = |base: usize| ActiveStoryState {
            max_active_story_id: number(tokens[base]),
            max_read_story_id: number(tokens[base + 1]),
            has_live_story: number(tokens[base + 2]) != 0,
        };
        match tokens[0] {
            b"state" => {
                let state = make(1);
                let (name, story_id) = state.describe();
                let _ = writeln!(
                    out,
                    "state a={} r={} live={} obj={} objid={}",
                    state.max_active_story_id,
                    state.max_read_story_id,
                    state.has_live_story as u8,
                    name,
                    story_id
                );
            }
            b"eq" => {
                let left = make(1);
                let right = make(4);
                let _ = writeln!(out, "eq={} ne={}", (left == right) as u8, (left != right) as u8);
            }
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}