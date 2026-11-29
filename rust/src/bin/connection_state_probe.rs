// (Unofficial) Rust side of the `connection_state` lane; the oracle is
// `tools/fixtures/connection_state_probe.cpp` over the real
// `td/telegram/ConnectionState.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin connection_state_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/connection_state_probe.exe <script.txt>
//        ... --check st_empty | st_oor
//
// Measured behaviour this side reproduces:
//   * each of the five legal states maps to one td_api ConnectionState class,
//     in the enum's own order, and the wrapper is an identity pass-through, so
//     `state` is exactly the class id the file-static
//     get_connection_state_object returns;
//   * Empty (5) never reaches td_api: it is the UNREACHABLE arm;
//   * a value past Empty falls to `default:` and LOG(FATAL);
//   * the release profile is `panic = "abort"`, so each bad arm is a hard exit
//     after the flushed `before` line, like the C++ CHECK/UNREACHABLE.

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{split_tokens, trim_line};

// td/generate/auto/td/telegram/td_api.h:
//   updateConnectionState::ID                = 1469292078
//   connectionStateWaitingForNetwork::ID     = 1695405912
//   connectionStateConnectingToProxy::ID     = -93187239
//   connectionStateConnecting::ID            = -1298400670
//   connectionStateUpdating::ID              = -188104009
//   connectionStateReady::ID                 = 48608492
const UPDATE_CONNECTION_STATE_ID: i32 = 1469292078;
const CONNECTION_STATE_WAITING_FOR_NETWORK_ID: i32 = 1695405912;
const CONNECTION_STATE_CONNECTING_TO_PROXY_ID: i32 = -93187239;
const CONNECTION_STATE_CONNECTING_ID: i32 = -1298400670;
const CONNECTION_STATE_UPDATING_ID: i32 = -188104009;
const CONNECTION_STATE_READY_ID: i32 = 48608492;

/// The probe's own enum-name table, in the enum's declaration order.
const STATE_NAMES: [&str; 6] = [
    "WaitingForNetwork",
    "ConnectingToProxy",
    "Connecting",
    "Updating",
    "Ready",
    "Empty",
];

/// `td::ConnectionState`:
/// `enum class ConnectionState : int32 { WaitingForNetwork, ConnectingToProxy,
///  Connecting, Updating, Ready, Empty }`.
/// Kept as a raw int so a 5 or 6 can exist and hit each bad arm, exactly like
/// `static_cast<ConnectionState>(5)` does in C++.
#[derive(Clone, Copy, PartialEq, Eq)]
struct ConnectionState(i32);

impl ConnectionState {
    const WAITING_FOR_NETWORK: ConnectionState = ConnectionState(0);
    const CONNECTING_TO_PROXY: ConnectionState = ConnectionState(1);
    const CONNECTING: ConnectionState = ConnectionState(2);
    const UPDATING: ConnectionState = ConnectionState(3);
    const READY: ConnectionState = ConnectionState(4);
    const EMPTY: ConnectionState = ConnectionState(5);

    /// `get_connection_state_object`: the td_api class, by its `ID`.
    /// `Empty` is the `UNREACHABLE` arm and anything else the `default:`
    /// `LOG(FATAL) << "State = " << static_cast<int32>(state)` arm.
    fn object_id(self) -> i32 {
        match self {
            ConnectionState::WAITING_FOR_NETWORK => CONNECTION_STATE_WAITING_FOR_NETWORK_ID,
            ConnectionState::CONNECTING_TO_PROXY => CONNECTION_STATE_CONNECTING_TO_PROXY_ID,
            ConnectionState::CONNECTING => CONNECTION_STATE_CONNECTING_ID,
            ConnectionState::UPDATING => CONNECTION_STATE_UPDATING_ID,
            ConnectionState::READY => CONNECTION_STATE_READY_ID,
            ConnectionState::EMPTY => panic!("get_connection_state_object(Empty): UNREACHABLE"),
            other => panic!("State = {}", other.0),
        }
    }

    /// The probe's own enum-name table; the six names are pinned to the enum
    /// order by the constants above and the `--selftest` cells.
    fn name(self) -> &'static str {
        match self.0 {
            0..=5 => STATE_NAMES[self.0 as usize],
            other => panic!("name({}): out of range", other),
        }
    }
}

fn parse_i32(token: &[u8]) -> i32 {
    std::str::from_utf8(token).unwrap().parse().unwrap()
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let mut out = std::io::stdout();
    if args.len() == 3 && args[1] == "--check" {
        let _ = writeln!(out, "before");
        out.flush().unwrap();
        match args[2].as_str() {
            // `get_update_connection_state_object(static_cast<ConnectionState>(5))`
            // builds the wrapper first, so the inner Empty arm is what aborts.
            "st_empty" => {
                let _ = writeln!(out, "after={}", ConnectionState::EMPTY.object_id());
            }
            "st_oor" => {
                let _ = writeln!(out, "after={}", ConnectionState(6).object_id());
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
        eprintln!("usage: connection_state_probe <script.txt>");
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
                let n = parse_i32(tokens[1]);
                if !(0..=4).contains(&n) {
                    eprintln!("st out of narration range");
                    std::process::exit(2);
                }
                let state = ConnectionState(n);
                let _ = writeln!(
                    out,
                    "st n={} update={} state={}",
                    n,
                    UPDATE_CONNECTION_STATE_ID,
                    state.object_id()
                );
            }
            b"name" => {
                let n = parse_i32(tokens[1]);
                if !(0..=5).contains(&n) {
                    eprintln!("name out of range");
                    std::process::exit(2);
                }
                let _ = writeln!(out, "name n={} text={}", n, ConnectionState(n).name());
            }
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }
    out.flush().unwrap();
}