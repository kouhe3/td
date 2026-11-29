// (Unofficial) Rust side of the `todo_completion` lane; the oracle is
// `tools/fixtures/todo_completion_probe.cpp` over the real
// `td/telegram/ToDoCompletion.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin todo_completion_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/todo_completion_probe.exe <script.txt>
//        ... --check null
//
// Measured behaviour this side reproduces:
//   * the constructor copies `id_`, `completed_by_dialog_id_` (the peer mapped
//     to a dialog id) and `date_` verbatim -- no clamping, no filtering;
//   * `is_valid()` is `dialog_id.is_valid() && date_ > 0`: both halves are
//     required, so `date = 0` and `date = -1` are invalid;
//   * `operator==` compares all three fields and `operator!=` is its negation;
//   * `add_dependencies` -> `Dependencies::add_message_sender_dependencies`:
//     a User dialog inserts its `UserId` into the private `user_ids` set (no
//     public getter -- mirrored as "nothing readable"), anything else inserts
//     the dialog id into `dialog_ids`, whose public getter the `deps` rows read
//     back, sorted;
//   * the null pointer panics (`CHECK(completion != nullptr)`), and the release
//     profile is `panic = "abort"`, so `--check null` is a hard exit after the
//     flushed `before` line, like the C++ CHECK.
//
// Lane preconditions (not judged here, mirrored only as far as this face reads
// them): `DialogId`'s peer->id mapping (user id, `-chat_id`,
// `-1000000000000 - channel_id`) and its validity ranges for those three
// dialog types. The script only feeds the three `Peer` subclasses the face can
// meet here; secret chats and other dialog kinds are never constructed.

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{split_tokens, trim_line};

// td/telegram/UserId.h, ChatId.h, ChannelId.h, DialogId.h.
const MAX_USER_ID: i64 = (1i64 << 40) - 1;
const MAX_CHAT_ID: i64 = 999_999_999_999;
const ZERO_CHANNEL_ID: i64 = -1_000_000_000_000;
const MAX_CHANNEL_ID: i64 = 1_000_000_000_000 - (1i64 << 31);

/// The `Peer` subclass the script names.
#[derive(Clone, Copy, PartialEq, Eq)]
enum PeerKind {
    User,
    Chat,
    Channel,
}

/// `telegram_api::todoCompletion`, reduced to the three fields the
/// constructor reads (its `completed_by_` peer already mapped to a dialog id).
struct ApiTodoCompletion {
    id: i32,
    dialog_id: i64,
    date: i32,
}

/// `td::ToDoCompletion`.
struct ToDoCompletion {
    id: i32,
    dialog_id: i64,
    date: i32,
}

/// `operator==` spelled out rather than derived: all three fields must match.
impl PartialEq for ToDoCompletion {
    fn eq(&self, other: &Self) -> bool {
        self.id == other.id && self.dialog_id == other.dialog_id && self.date == other.date
    }
}

impl Eq for ToDoCompletion {}

impl ToDoCompletion {
    /// The constructor: `CHECK(completion != nullptr)` then copy three fields.
    fn from_api(completion: Option<ApiTodoCompletion>) -> Self {
        let completion = match completion {
            Some(completion) => completion,
            None => panic!("CHECK(completion != nullptr)"),
        };
        ToDoCompletion {
            id: completion.id,
            dialog_id: completion.dialog_id,
            date: completion.date,
        }
    }

    /// `completed_by_dialog_id_.is_valid() && date_ > 0`.
    fn is_valid(&self) -> bool {
        dialog_is_valid(self.dialog_id) && self.date > 0
    }
}

fn is_valid_user(user_id: i64) -> bool {
    0 < user_id && user_id <= MAX_USER_ID
}

fn is_valid_chat(chat_id: i64) -> bool {
    0 < chat_id && chat_id <= MAX_CHAT_ID
}

fn is_valid_channel(channel_id: i64) -> bool {
    0 < channel_id && channel_id < MAX_CHANNEL_ID
}

/// `DialogId::get_peer_id` for the three `Peer` subclasses this lane builds:
/// an invalid peer id yields dialog id 0 (the LOG(ERROR) arm).
fn dialog_id_of(kind: PeerKind, peer_id: i64) -> i64 {
    match kind {
        PeerKind::User => {
            if is_valid_user(peer_id) {
                peer_id
            } else {
                0
            }
        }
        PeerKind::Chat => {
            if is_valid_chat(peer_id) {
                -peer_id
            } else {
                0
            }
        }
        PeerKind::Channel => {
            if is_valid_channel(peer_id) {
                ZERO_CHANNEL_ID - peer_id
            } else {
                0
            }
        }
    }
}

/// `DialogId::is_valid()` (== `get_type() != None`) over the three dialog types
/// this lane can construct.
fn dialog_is_valid(dialog_id: i64) -> bool {
    (-MAX_CHAT_ID..=-1).contains(&dialog_id)
        || (ZERO_CHANNEL_ID - MAX_CHANNEL_ID..ZERO_CHANNEL_ID).contains(&dialog_id)
        || is_valid_user(dialog_id)
}

/// `Dependencies::add_message_sender_dependencies`: a User dialog only touches
/// the private `user_ids` set (nothing readable); anything else goes through
/// `add_dialog_and_dependencies`, which inserts a valid dialog id.
fn dependency_dialog_ids(dialog_id: i64) -> Vec<i64> {
    if dialog_is_valid(dialog_id) && !is_valid_user(dialog_id) {
        vec![dialog_id]
    } else {
        Vec::new()
    }
}

fn parse_kind(token: &[u8]) -> PeerKind {
    match token {
        b"user" => PeerKind::User,
        b"chat" => PeerKind::Chat,
        b"channel" => PeerKind::Channel,
        _ => {
            eprintln!("bad peer kind");
            std::process::exit(2);
        }
    }
}

fn parse_i64(token: &[u8]) -> i64 {
    std::str::from_utf8(token).unwrap().parse().unwrap()
}

fn parse_i32(token: &[u8]) -> i32 {
    parse_i64(token) as i32
}

fn require_token_count(tokens: &[&[u8]], count: usize, command: &str) {
    if tokens.len() != count {
        eprintln!("bad {} command", command);
        std::process::exit(2);
    }
}

/// `<id> <peer kind> <peer id> <date>` -> one value.
fn parse_completion(tokens: &[&[u8]], start: usize) -> ToDoCompletion {
    let id = parse_i32(tokens[start]);
    let kind = parse_kind(tokens[start + 1]);
    let peer_id = parse_i64(tokens[start + 2]);
    let date = parse_i32(tokens[start + 3]);
    ToDoCompletion::from_api(Some(ApiTodoCompletion {
        id,
        dialog_id: dialog_id_of(kind, peer_id),
        date,
    }))
}

fn render_deps(ids: &[i64]) -> String {
    let body = if ids.is_empty() {
        "-".to_owned()
    } else {
        ids.iter()
            .map(|id| id.to_string())
            .collect::<Vec<_>>()
            .join(",")
    };
    format!("deps n={} ids={}", ids.len(), body)
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let mut out = std::io::stdout();
    if args.len() == 3 && args[1] == "--check" {
        let _ = writeln!(out, "before");
        out.flush().unwrap();
        match args[2].as_str() {
            // `CHECK(completion != nullptr)` in the constructor.
            "null" => {
                let completion = ToDoCompletion::from_api(None);
                let _ = writeln!(out, "after id={} date={}", completion.id, completion.date);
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
        eprintln!("usage: todo_completion_probe <script.txt>");
        std::process::exit(2);
    }

    let script = match std::fs::read(&args[1]) {
        Ok(script) => script,
        Err(error) => {
            eprintln!("cannot read {:?}: {}", args[1], error);
            std::process::exit(2);
        }
    };

    for raw_line in script.split(|c| *c == b'\n') {
        let line = trim_line(raw_line);
        if line.is_empty() || line[0] == b'#' {
            continue;
        }
        let tokens = split_tokens(line);
        match tokens[0] {
            b"tdc" => {
                require_token_count(&tokens, 5, "tdc");
                let completion = parse_completion(&tokens, 1);
                let _ = writeln!(
                    out,
                    "tdc id={} dialog={} valid={} date={}",
                    completion.id,
                    completion.dialog_id,
                    u8::from(completion.is_valid()),
                    completion.date
                );
            }
            b"cmp" => {
                require_token_count(&tokens, 9, "cmp");
                let first = parse_completion(&tokens, 1);
                let second = parse_completion(&tokens, 5);
                let _ = writeln!(
                    out,
                    "cmp eq={} ne={}",
                    u8::from(first == second),
                    u8::from(first != second)
                );
            }
            b"deps" => {
                require_token_count(&tokens, 3, "deps");
                let kind = parse_kind(tokens[1]);
                let peer_id = parse_i64(tokens[2]);
                // id/date are unread by add_dependencies; only the dialog matters.
                let mut ids = dependency_dialog_ids(dialog_id_of(kind, peer_id));
                ids.sort_unstable();
                let _ = writeln!(out, "{}", render_deps(&ids));
            }
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }
    out.flush().unwrap();
}