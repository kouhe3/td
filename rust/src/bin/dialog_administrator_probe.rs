// (Unofficial) Rust side of the `dialog_administrator` lane; the oracle is
// `tools/fixtures/dialog_administrator_probe.cpp` over the real
// `td/telegram/DialogAdministrator.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin dialog_administrator_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/dialog_administrator_probe.exe <script.txt>
//        ... --check nonadmin
//
// Measured behaviour this side reproduces:
//   * `DialogAdministrator(UserId, const DialogParticipantStatus &)` checks
//     `status.is_administrator()` and copies `user_id`, `rank`, `is_creator`,
//     `can_be_edited` -- nothing else;
//   * `Creator(...)` has no can_be_edited argument, so a creator status always
//     reports `can_be_edited() == false`; the script's `<editable>` token is
//     dead on that arm, exactly as in C++;
//   * the forced-administrator status constructor
//     `(bool can_be_edited, chatAdminRights&&, rank, ChannelType)` keeps the
//     bool, so admin rows report `edited=<editable>`;
//   * `operator<<` prints
//     `ChatAdministrator[user <id>, title = <rank>, is_owner = <0|1>,
//     can_be_edited = <0|1>]` with StringBuilder's `true`/`false` bools and
//     `UserId`'s `user <id>` prefix -- byte for byte;
//   * the constructor never looks at `UserId::is_valid()` (that CHECK lives in
//     `get_chat_administrator_object`, which needs a `UserManager` and is
//     blocked for this lane), so `UserId(0)` and `MAX_USER_ID + 1` both go
//     straight through.
//
// The reachable abort arm is `--check nonadmin`: a `Member` status trips
// `CHECK(status.is_administrator())`. The release profile is `panic = "abort"`,
// so it is a hard exit after the flushed `before` line, like the C++ CHECK.
//
// Lane precondition: ranks are shorter than 16 bytes and contain no
// "empty" (control) characters, so `DialogParticipantStatus`'s own
// `strip_empty_characters(rank, 16)` is the identity on them; that stripping
// belongs to `DialogParticipantStatus`, which this lane does not judge.

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{split_tokens, trim_line};

/// `td::DialogParticipantStatus`, reduced to the four questions the
/// `DialogAdministrator` constructor asks of it.
struct Status {
    is_administrator: bool,
    is_creator: bool,
    can_be_edited: bool,
    rank: Vec<u8>,
}

/// `DialogParticipantStatus::Creator(is_member, is_anonymous, rank)`:
/// Type::Creator with all rights, never CAN_BE_EDITED.
fn creator_status(rank: Vec<u8>) -> Status {
    Status {
        is_administrator: true,
        is_creator: true,
        can_be_edited: false,
        rank,
    }
}

/// `DialogParticipantStatus(can_be_edited, chatAdminRights&&, rank, ChannelType)`
/// with one non-zero right: Type::Administrator, CAN_BE_EDITED = can_be_edited.
fn admin_status(rank: Vec<u8>, editable: bool) -> Status {
    Status {
        is_administrator: true,
        is_creator: false,
        can_be_edited: editable,
        rank,
    }
}

/// `DialogParticipantStatus::Member(0, "")`: not an administrator.
fn member_status() -> Status {
    Status {
        is_administrator: false,
        is_creator: false,
        can_be_edited: false,
        rank: Vec::new(),
    }
}

/// `td::DialogAdministrator`.
struct DialogAdministrator {
    user_id: i64,
    rank: Vec<u8>,
    is_creator: bool,
    can_be_edited: bool,
}

impl DialogAdministrator {
    /// `DialogAdministrator(UserId, const DialogParticipantStatus &)`.
    fn new(user_id: i64, status: &Status) -> DialogAdministrator {
        assert!(
            status.is_administrator,
            "CHECK(status.is_administrator()) failed"
        );
        DialogAdministrator {
            user_id,
            rank: status.rank.clone(),
            is_creator: status.is_creator,
            can_be_edited: status.can_be_edited,
        }
    }

    /// `operator<<`: `"ChatAdministrator[" << user_id << ", title = " << rank
    /// << ", is_owner = " << is_creator << ", can_be_edited = "
    /// << can_be_edited << ']'`, with `UserId` printing `user <id>`.
    fn print(&self) -> Vec<u8> {
        let mut out = Vec::new();
        out.extend_from_slice(b"ChatAdministrator[user ");
        out.extend_from_slice(self.user_id.to_string().as_bytes());
        out.extend_from_slice(b", title = ");
        out.extend_from_slice(&self.rank);
        out.extend_from_slice(b", is_owner = ");
        out.extend_from_slice(bool_text(self.is_creator));
        out.extend_from_slice(b", can_be_edited = ");
        out.extend_from_slice(bool_text(self.can_be_edited));
        out.push(b']');
        out
    }
}

/// StringBuilder's `bool`: `true` / `false`.
fn bool_text(value: bool) -> &'static [u8] {
    if value {
        b"true"
    } else {
        b"false"
    }
}

fn hex_digit(c: u8) -> u8 {
    match c {
        b'0'..=b'9' => c - b'0',
        b'a'..=b'f' => c - b'a' + 10,
        b'A'..=b'F' => c - b'A' + 10,
        _ => panic!("bad hex digit"),
    }
}

/// `-` is the empty string, anything else is even-length hex.
fn parse_hex(token: &[u8]) -> Vec<u8> {
    if token == b"-" {
        return Vec::new();
    }
    assert!(token.len() % 2 == 0, "odd hex length");
    token
        .chunks(2)
        .map(|pair| (hex_digit(pair[0]) << 4) | hex_digit(pair[1]))
        .collect()
}

fn to_hex(bytes: &[u8]) -> String {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        out.push(DIGITS[(byte >> 4) as usize] as char);
        out.push(DIGITS[(byte & 0x0F) as usize] as char);
    }
    out
}

fn status_for(mode: &[u8], rank: Vec<u8>, editable: bool) -> Status {
    match mode {
        b"creator" => creator_status(rank),
        b"admin" => admin_status(rank, editable),
        _ => panic!("bad mode"),
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let mut stdout = std::io::stdout();
    if args.len() == 3 && args[1] == "--check" {
        stdout.write_all(b"before\n").unwrap();
        stdout.flush().unwrap();
        match args[2].as_str() {
            "nonadmin" => {
                let status = member_status();
                let administrator = DialogAdministrator::new(42, &status);
                println!("after={}", String::from_utf8_lossy(&administrator.print()));
            }
            other => {
                eprintln!("unknown check case {other}");
                std::process::exit(2);
            }
        }
        return;
    }
    if args.len() != 2 {
        eprintln!("usage: dialog_administrator_probe <script.txt>");
        std::process::exit(2);
    }

    let script = std::fs::read(&args[1]).unwrap_or_else(|e| {
        eprintln!("cannot open {}: {e}", args[1]);
        std::process::exit(2);
    });
    for raw_line in script.split(|c| *c == b'\n') {
        let line = trim_line(raw_line);
        if line.is_empty() || line[0] == b'#' {
            continue;
        }
        let tokens = split_tokens(line);
        match tokens[0] {
            b"adm" => {
                assert_eq!(tokens.len(), 5, "adm needs 4 arguments");
                let user_id: i64 = std::str::from_utf8(tokens[1]).unwrap().parse().unwrap();
                let rank = parse_hex(tokens[3]);
                let editable = tokens[4] == b"1";
                let status = status_for(tokens[2], rank, editable);
                let administrator = DialogAdministrator::new(user_id, &status);

                let mut out = Vec::new();
                out.extend_from_slice(b"adm user=");
                out.extend_from_slice(administrator.user_id.to_string().as_bytes());
                out.extend_from_slice(b" rank=");
                out.extend_from_slice(to_hex(&administrator.rank).as_bytes());
                out.extend_from_slice(b" creator=");
                out.extend_from_slice(if administrator.is_creator { b"1" } else { b"0" });
                out.extend_from_slice(b" edited=");
                out.extend_from_slice(if administrator.can_be_edited {
                    b"1"
                } else {
                    b"0"
                });
                out.extend_from_slice(b" print=");
                out.extend_from_slice(&administrator.print());
                out.push(b'\n');
                stdout.write_all(&out).unwrap();
            }
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }
    stdout.flush().unwrap();
}