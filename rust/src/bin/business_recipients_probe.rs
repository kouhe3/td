// (Unofficial) Rust side of the `business_recipients` lane; the oracle is
// `tools/fixtures/business_recipients_probe.cpp` over the real
// `td/telegram/BusinessRecipients.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin business_recipients_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/business_recipients_probe.exe <script.txt>
//
// Rules this side reproduces (README of the probe spells the C++ out):
//   * the wire constructor keeps `0 < id <= 2^40 - 1` only, in the wire order,
//     duplicates included (`UserId::get_user_ids(users_, true)`);
//   * the `td_api` constructor keeps dialog ids of `DialogType::User` only and
//     reads the excluded list only when `allow_excluded`, appending it to the
//     tail of `user_ids_` and clearing it when `exclude_selected_` is set;
//   * `operator<<` prints `received by [all private chats except ]{user N, …}`
//     followed by one `, <clause> ` per set switch, in the order contacts,
//     non-contacts, existing chats, new chats, with `excluded_user_ids_`
//     never printed;
//   * `operator==` compares all seven members, `excluded_user_ids_` included.

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../telegram_dialog_id.rs"]
mod telegram_dialog_id;

use script_tokens::{parse_flag, split_tokens, trim_line};
use telegram_dialog_id::{DialogId, DialogType, MAX_USER_ID};

/// `UserId::is_valid()`: `0 < id <= (1 << 40) - 1`.
fn user_id_is_valid(id: i64) -> bool {
    0 < id && id <= MAX_USER_ID
}

/// `UserId::get_user_ids(ids, true)`, spelled out: filter only, no dedupe and
/// no sorting.
fn valid_user_ids(ids: &[i64]) -> Vec<i64> {
    ids.iter().copied().filter(|id| user_id_is_valid(*id)).collect()
}

#[derive(Clone, PartialEq, Eq)]
struct BusinessRecipients {
    user_ids: Vec<i64>,
    excluded_user_ids: Vec<i64>,
    existing_chats: bool,
    new_chats: bool,
    contacts: bool,
    non_contacts: bool,
    exclude_selected: bool,
}

impl BusinessRecipients {
    fn from_wire(
        users: &[i64],
        existing_chats: bool,
        new_chats: bool,
        contacts: bool,
        non_contacts: bool,
        exclude_selected: bool,
    ) -> BusinessRecipients {
        BusinessRecipients {
            user_ids: valid_user_ids(users),
            excluded_user_ids: Vec::new(),
            existing_chats,
            new_chats,
            contacts,
            non_contacts,
            exclude_selected,
        }
    }

    fn from_bot(
        users: &[i64],
        exclude_users: &[i64],
        existing_chats: bool,
        new_chats: bool,
        contacts: bool,
        non_contacts: bool,
        exclude_selected: bool,
    ) -> BusinessRecipients {
        BusinessRecipients {
            user_ids: valid_user_ids(users),
            excluded_user_ids: valid_user_ids(exclude_users),
            existing_chats,
            new_chats,
            contacts,
            non_contacts,
            exclude_selected,
        }
    }

    fn from_td(
        chat_ids: &[i64],
        excluded_chat_ids: &[i64],
        allow_excluded: bool,
        existing_chats: bool,
        new_chats: bool,
        contacts: bool,
        non_contacts: bool,
        exclude_selected: bool,
    ) -> BusinessRecipients {
        let mut user_ids = Vec::new();
        for chat_id in chat_ids {
            let dialog = DialogId::from_int64(*chat_id);
            if dialog.get_type() == DialogType::User {
                user_ids.push(dialog.get_user_id());
            }
        }
        let mut excluded_user_ids = Vec::new();
        if allow_excluded {
            for chat_id in excluded_chat_ids {
                let dialog = DialogId::from_int64(*chat_id);
                if dialog.get_type() == DialogType::User {
                    excluded_user_ids.push(dialog.get_user_id());
                }
            }
            if exclude_selected {
                user_ids.append(&mut excluded_user_ids);
            }
        }
        BusinessRecipients {
            user_ids,
            excluded_user_ids,
            existing_chats,
            new_chats,
            contacts,
            non_contacts,
            exclude_selected,
        }
    }

    /// `operator<<` verbatim, spaces included.
    fn render(&self) -> String {
        let mut out = String::from("received by ");
        if self.exclude_selected {
            out.push_str("all private chats except ");
        }
        out.push('{');
        for (index, user_id) in self.user_ids.iter().enumerate() {
            if index > 0 {
                out.push_str(", ");
            }
            out.push_str("user ");
            out.push_str(&user_id.to_string());
        }
        out.push('}');
        if self.contacts {
            out.push_str(", contacts ");
        }
        if self.non_contacts {
            out.push_str(", non-contacts ");
        }
        if self.existing_chats {
            out.push_str(", existing chats ");
        }
        if self.new_chats {
            out.push_str(", new chats ");
        }
        out
    }
}

fn hex_bytes(bytes: &[u8]) -> String {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        out.push(DIGITS[(byte >> 4) as usize] as char);
        out.push(DIGITS[(byte & 15) as usize] as char);
    }
    out
}

fn parse_i64(token: &[u8]) -> i64 {
    std::str::from_utf8(token)
        .unwrap_or_else(|_| panic!("bad integer token"))
        .parse()
        .unwrap_or_else(|_| panic!("bad integer token"))
}

fn parse_i64_list(token: &[u8]) -> Vec<i64> {
    if token == b"-" {
        return Vec::new();
    }
    token.split(|c| *c == b',').map(parse_i64).collect()
}

struct Writer<'a> {
    stdout: &'a mut dyn Write,
}

impl Writer<'_> {
    fn line(&mut self, text: &str) {
        self.stdout.write_all(text.as_bytes()).unwrap();
        self.stdout.write_all(b"\n").unwrap();
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: business_recipients_probe <script.txt>");
        std::process::exit(2);
    }
    let script = std::fs::read(&args[1]).unwrap_or_else(|e| {
        eprintln!("cannot open {}: {e}", args[1]);
        std::process::exit(2);
    });

    let mut stdout = std::io::stdout();
    let mut writer = Writer { stdout: &mut stdout };
    for raw_line in script.split(|c| *c == b'\n') {
        let line = trim_line(raw_line);
        if line.is_empty() || line[0] == b'#' {
            continue;
        }
        let tokens = split_tokens(line);
        match tokens[0] {
            b"wire" => {
                assert_eq!(tokens.len(), 7, "wire needs 6 arguments");
                let recipients = BusinessRecipients::from_wire(
                    &parse_i64_list(tokens[1]),
                    parse_flag(tokens[2]),
                    parse_flag(tokens[3]),
                    parse_flag(tokens[4]),
                    parse_flag(tokens[5]),
                    parse_flag(tokens[6]),
                );
                writer.line(&format!("br src=wire print={}", hex_bytes(recipients.render().as_bytes())));
            }
            b"bot" => {
                assert_eq!(tokens.len(), 8, "bot needs 7 arguments");
                let recipients = BusinessRecipients::from_bot(
                    &parse_i64_list(tokens[1]),
                    &parse_i64_list(tokens[2]),
                    parse_flag(tokens[3]),
                    parse_flag(tokens[4]),
                    parse_flag(tokens[5]),
                    parse_flag(tokens[6]),
                    parse_flag(tokens[7]),
                );
                writer.line(&format!("br src=bot print={}", hex_bytes(recipients.render().as_bytes())));
            }
            b"td" => {
                assert_eq!(tokens.len(), 9, "td needs 8 arguments");
                let recipients = BusinessRecipients::from_td(
                    &parse_i64_list(tokens[1]),
                    &parse_i64_list(tokens[2]),
                    parse_flag(tokens[3]),
                    parse_flag(tokens[4]),
                    parse_flag(tokens[5]),
                    parse_flag(tokens[6]),
                    parse_flag(tokens[7]),
                    parse_flag(tokens[8]),
                );
                writer.line(&format!("br src=td print={}", hex_bytes(recipients.render().as_bytes())));
            }
            b"eqw" => {
                assert_eq!(tokens.len(), 13, "eqw needs 12 arguments");
                let left = BusinessRecipients::from_wire(
                    &parse_i64_list(tokens[1]),
                    parse_flag(tokens[2]),
                    parse_flag(tokens[3]),
                    parse_flag(tokens[4]),
                    parse_flag(tokens[5]),
                    parse_flag(tokens[6]),
                );
                let right = BusinessRecipients::from_wire(
                    &parse_i64_list(tokens[7]),
                    parse_flag(tokens[8]),
                    parse_flag(tokens[9]),
                    parse_flag(tokens[10]),
                    parse_flag(tokens[11]),
                    parse_flag(tokens[12]),
                );
                writer.line(&equality(&left, &right));
            }
            b"eqb" => {
                assert_eq!(tokens.len(), 15, "eqb needs 14 arguments");
                let left = BusinessRecipients::from_bot(
                    &parse_i64_list(tokens[1]),
                    &parse_i64_list(tokens[2]),
                    parse_flag(tokens[3]),
                    parse_flag(tokens[4]),
                    parse_flag(tokens[5]),
                    parse_flag(tokens[6]),
                    parse_flag(tokens[7]),
                );
                let right = BusinessRecipients::from_bot(
                    &parse_i64_list(tokens[8]),
                    &parse_i64_list(tokens[9]),
                    parse_flag(tokens[10]),
                    parse_flag(tokens[11]),
                    parse_flag(tokens[12]),
                    parse_flag(tokens[13]),
                    parse_flag(tokens[14]),
                );
                writer.line(&equality(&left, &right));
            }
            b"eqt" => {
                assert_eq!(tokens.len(), 17, "eqt needs 16 arguments");
                let left = BusinessRecipients::from_td(
                    &parse_i64_list(tokens[1]),
                    &parse_i64_list(tokens[2]),
                    parse_flag(tokens[3]),
                    parse_flag(tokens[4]),
                    parse_flag(tokens[5]),
                    parse_flag(tokens[6]),
                    parse_flag(tokens[7]),
                    parse_flag(tokens[8]),
                );
                let right = BusinessRecipients::from_td(
                    &parse_i64_list(tokens[9]),
                    &parse_i64_list(tokens[10]),
                    parse_flag(tokens[11]),
                    parse_flag(tokens[12]),
                    parse_flag(tokens[13]),
                    parse_flag(tokens[14]),
                    parse_flag(tokens[15]),
                    parse_flag(tokens[16]),
                );
                writer.line(&equality(&left, &right));
            }
            b"eqwb" => {
                assert_eq!(tokens.len(), 14, "eqwb needs 13 arguments");
                let left = BusinessRecipients::from_wire(
                    &parse_i64_list(tokens[1]),
                    parse_flag(tokens[2]),
                    parse_flag(tokens[3]),
                    parse_flag(tokens[4]),
                    parse_flag(tokens[5]),
                    parse_flag(tokens[6]),
                );
                let right = BusinessRecipients::from_bot(
                    &parse_i64_list(tokens[7]),
                    &parse_i64_list(tokens[8]),
                    parse_flag(tokens[9]),
                    parse_flag(tokens[10]),
                    parse_flag(tokens[11]),
                    parse_flag(tokens[12]),
                    parse_flag(tokens[13]),
                );
                writer.line(&equality(&left, &right));
            }
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}

fn equality(left: &BusinessRecipients, right: &BusinessRecipients) -> String {
    let equal = left == right;
    format!("eq={} ne={}", equal as i32, (!equal) as i32)
}