// (Unofficial) Rust side of the `input_dialog_id` lane; the oracle is
// `tools/fixtures/input_dialog_id_probe.cpp` over the real
// `td/telegram/InputDialogId.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin input_dialog_id_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/input_dialog_id_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe; `--check <case>`
// exists only so the harness can compare "did the process abort".

use std::collections::HashSet;
use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../telegram_dialog_id.rs"]
mod telegram_dialog_id;

#[allow(dead_code)]
#[path = "../telegram_input_dialog_id.rs"]
mod telegram_input_dialog_id;

use script_tokens::{split_tokens, trim_line};
use telegram_dialog_id::{DialogId, DialogType};
use telegram_input_dialog_id::{InputDialogId, InputPeer, INPUT_DIALOG_PEER_ID};

fn type_name(t: DialogType) -> &'static str {
    match t {
        DialogType::None => "None",
        DialogType::User => "User",
        DialogType::Chat => "Chat",
        DialogType::Channel => "Channel",
        DialogType::SecretChat => "SecretChat",
    }
}

fn parse_i64(token: &[u8]) -> i64 {
    let mut value: i64 = 0;
    let mut negative = false;
    let mut digits = token;
    if digits.first() == Some(&b'-') {
        negative = true;
        digits = &digits[1..];
    }
    assert!(!digits.is_empty(), "bad integer");
    for c in digits {
        assert!(c.is_ascii_digit(), "bad integer");
        value = value * 10 + i64::from(c - b'0');
    }
    if negative {
        -value
    } else {
        value
    }
}

struct Spec {
    kind: u8,
    id: i64,
    hash: i64,
}

/// `u<id>:<hash>` / `c<id>` / `h<id>:<hash>` / `s<id>` / `e` / `f` / `-`.
fn parse_spec(token: &[u8]) -> Spec {
    assert!(!token.is_empty(), "empty spec");
    let kind = token[0];
    let rest = &token[1..];
    let mut spec = Spec {
        kind,
        id: 0,
        hash: 0,
    };
    match kind {
        b'u' | b'h' => {
            let colon = rest
                .iter()
                .position(|c| *c == b':')
                .expect("missing access hash");
            spec.id = parse_i64(&rest[..colon]);
            spec.hash = parse_i64(&rest[colon + 1..]);
        }
        b'c' | b's' => {
            spec.id = parse_i64(rest);
        }
        b'e' | b'f' | b'-' => {}
        _ => {
            eprintln!("bad spec kind");
            std::process::exit(2);
        }
    }
    spec
}

fn parse_spec_csv(token: &[u8]) -> Vec<Spec> {
    if token == b"none" {
        return Vec::new();
    }
    token.split(|c| *c == b',').map(parse_spec).collect()
}

fn make_peer(spec: &Spec) -> Option<InputPeer> {
    match spec.kind {
        b'u' => Some(InputPeer::User {
            user_id: spec.id,
            access_hash: spec.hash,
        }),
        b'c' => Some(InputPeer::Chat { chat_id: spec.id }),
        b'h' => Some(InputPeer::Channel {
            channel_id: spec.id,
            access_hash: spec.hash,
        }),
        b'e' => Some(InputPeer::Empty),
        b'f' => Some(InputPeer::SelfPeer),
        _ => None,
    }
}

fn make_dialog(spec: &Spec) -> DialogId {
    match spec.kind {
        b'u' => DialogId::from_user(spec.id),
        b'c' => DialogId::from_chat(spec.id),
        b'h' => DialogId::from_channel(spec.id),
        b's' => DialogId::from_secret(spec.id as i32),
        _ => DialogId::from_int64(0),
    }
}

fn make_input_dialog_id(spec: &Spec) -> InputDialogId {
    match spec.kind {
        b'-' => InputDialogId::default(),
        b's' => InputDialogId::from_dialog(make_dialog(spec)),
        _ => InputDialogId::from_peer(&make_peer(spec).expect("wire peer")),
    }
}

fn render_peer(peer: Option<&InputPeer>) -> String {
    match peer {
        Some(peer) => peer.render(),
        None => "null".to_string(),
    }
}

fn print_input_dialog_id(prefix: &str, input_dialog_id: &InputDialogId) {
    let dialog_id = input_dialog_id.get_dialog_id();
    println!(
        "{} t={} valid={} raw={} print={} peer={}",
        prefix,
        type_name(dialog_id.get_type()),
        input_dialog_id.is_valid() as u8,
        dialog_id.id,
        dialog_id.render(),
        render_peer(input_dialog_id.get_input_peer().as_ref())
    );
}

fn print_items(input_dialog_ids: &[InputDialogId]) {
    for input_dialog_id in input_dialog_ids {
        print_input_dialog_id(" item", input_dialog_id);
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() == 3 && args[1] == "--check" {
        match args[2].as_str() {
            "null_peer" => {
                print!("before=null\n");
                let _ = std::io::stdout().flush();
                std::process::abort();
            }
            "null_in_list" => {
                print!("before=list\n");
                let _ = std::io::stdout().flush();
                std::process::abort();
            }
            "secret_peers" => {
                print!("before=secret\n");
                let _ = std::io::stdout().flush();
                let ids = vec![InputDialogId::from_dialog(DialogId::from_secret(5))];
                let _ = InputDialogId::get_input_peers(&ids);
                unreachable!();
            }
            "invalid_peers" => {
                print!("before=invalid\n");
                let _ = std::io::stdout().flush();
                let ids = vec![InputDialogId::default()];
                let _ = InputDialogId::get_input_peers(&ids);
                unreachable!();
            }
            _ => {
                eprintln!("unknown check case");
                std::process::exit(2);
            }
        }
    }

    if args.len() != 2 {
        eprintln!("usage: input_dialog_id_probe <script.txt>");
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
            b"mk" => {
                let input_dialog_id = make_input_dialog_id(&parse_spec(tokens[1]));
                print_input_dialog_id("mk", &input_dialog_id);
            }
            b"peer" => {
                let input_dialog_id = make_input_dialog_id(&parse_spec(tokens[1]));
                println!(
                    "peer peer={}",
                    render_peer(input_dialog_id.get_input_peer().as_ref())
                );
            }
            b"list" => {
                let mut peers = Vec::new();
                for spec in parse_spec_csv(tokens[1]) {
                    match make_peer(&spec) {
                        Some(peer) => peers.push(peer),
                        None => {
                            eprintln!("list only takes wire peers");
                            std::process::exit(2);
                        }
                    }
                }
                let mut added: HashSet<i64> = HashSet::new();
                if tokens.len() > 2 && tokens[2] != b"none" {
                    for spec in parse_spec_csv(tokens[2]) {
                        added.insert(make_dialog(&spec).id);
                    }
                }
                let result = InputDialogId::get_input_dialog_ids(&peers, &mut added);
                println!("list n={}", result.len());
                print_items(&result);
            }
            b"peers" => {
                let ids: Vec<InputDialogId> = parse_spec_csv(tokens[1])
                    .iter()
                    .map(make_input_dialog_id)
                    .collect();
                let peers = InputDialogId::get_input_peers(&ids);
                println!("peers n={}", peers.len());
                for peer in &peers {
                    println!(" item peer={}", peer.render());
                }
            }
            b"dpeers" => {
                let ids: Vec<InputDialogId> = parse_spec_csv(tokens[1])
                    .iter()
                    .map(make_input_dialog_id)
                    .collect();
                let peers = InputDialogId::get_input_dialog_peers(&ids);
                println!("dpeers n={}", peers.len());
                for peer in &peers {
                    println!(" item id={} peer={}", INPUT_DIALOG_PEER_ID, peer.render());
                }
            }
            b"equiv" => {
                let separator = tokens
                    .iter()
                    .position(|token| *token == b";;")
                    .unwrap_or_else(|| {
                        eprintln!("equiv needs a ;; separator");
                        std::process::exit(2);
                    });
                let mut lhs = Vec::new();
                for token in &tokens[1..separator] {
                    for spec in parse_spec_csv(token) {
                        lhs.push(make_input_dialog_id(&spec));
                    }
                }
                let mut rhs = Vec::new();
                for token in &tokens[separator + 1..] {
                    for spec in parse_spec_csv(token) {
                        rhs.push(make_input_dialog_id(&spec));
                    }
                }
                println!(
                    "equiv eq={}",
                    InputDialogId::are_equivalent(&lhs, &rhs) as u8
                );
            }
            b"contains" | b"remove" => {
                let mut ids: Vec<InputDialogId> = parse_spec_csv(tokens[1])
                    .iter()
                    .map(make_input_dialog_id)
                    .collect();
                let dialog_id = make_dialog(&parse_spec(tokens[2]));
                if tokens[0] == b"contains" {
                    println!(
                        "contains e={}",
                        InputDialogId::contains(&ids, dialog_id) as u8
                    );
                } else {
                    let removed = InputDialogId::remove(&mut ids, dialog_id);
                    println!("remove removed={} n={}", removed as u8, ids.len());
                    print_items(&ids);
                }
            }
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }
}