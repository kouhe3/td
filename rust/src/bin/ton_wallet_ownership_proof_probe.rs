// (Unofficial) Rust side of the `ton_wallet_ownership_proof` lane; the oracle is
// `tools/fixtures/ton_wallet_ownership_proof_probe.cpp` over the real
// `td/telegram/TonWalletOwnershipProof.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin ton_wallet_ownership_proof_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/ton_wallet_ownership_proof_probe.exe <script.txt>
//
// Measured behaviour this side reproduces, in the same branch order:
//   1. a null `proof` fails with `400 "Proof must be non-empty"`;
//   2. otherwise `public_key_.size() != 32` (Ed25519::PrivateKey::LENGTH) fails
//      with `400 "Invalid public key specified"` -- this check runs BEFORE the
//      signature one, so a wrong public key hides a wrong signature;
//   3. `signature_.size() != 64` fails with `400 "Invalid signature specified"`;
//   4. otherwise the public key is copied, the timestamp is carried over
//      unchanged (it is never validated) and the signature is copied into the
//      `telegram_api::walletOwnershipProof` object.
//
// Only the branch order and the byte copy are mirrored; `BufferSlice` and
// `Ed25519` are outside this lane (the length 32 is the observed constant, not
// a reimplementation of the key type).
//
// Commands: `twp <hex public key> <timestamp i32> <hex signature>` (`-` is
// empty) and `twpnull`. Output:
//   twp ok ts=<v> pub=<hex> sig=<hex>
//   twp err code=<c> msg=<text>

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{hex_digit, split_tokens, trim_line};

/// `Ed25519::PrivateKey::LENGTH` -- the public-key check's constant.
const PUBLIC_KEY_LENGTH: usize = 32;
/// The signature check's constant (spelled `64u` in the C++ source).
const SIGNATURE_LENGTH: usize = 64;

/// `td::td_api::tonWalletOwnershipProof` -- the three public fields the face reads.
struct ApiProof {
    public_key: Vec<u8>,
    timestamp: i32,
    signature: Vec<u8>,
}

/// `td::TonWalletOwnershipProof`: `public_key_` plus the built
/// `telegram_api::walletOwnershipProof`, flattened to the values the probe
/// reads back.
struct Proof {
    public_key: Vec<u8>,
    timestamp: i32,
    signature: Vec<u8>,
}

impl Proof {
    fn get_ton_wallet_ownership_proof(proof: Option<ApiProof>) -> Result<Self, (i32, &'static str)> {
        let proof = match proof {
            Some(proof) => proof,
            None => return Err((400, "Proof must be non-empty")),
        };
        if proof.public_key.len() != PUBLIC_KEY_LENGTH {
            return Err((400, "Invalid public key specified"));
        }
        if proof.signature.len() != SIGNATURE_LENGTH {
            return Err((400, "Invalid signature specified"));
        }
        Ok(Proof {
            public_key: proof.public_key,
            timestamp: proof.timestamp,
            signature: proof.signature,
        })
    }
}

fn parse_i32(token: &[u8]) -> i32 {
    std::str::from_utf8(token).unwrap().parse().unwrap()
}

fn decode_hex(token: &[u8]) -> Vec<u8> {
    if token == b"-" {
        return Vec::new();
    }
    if token.len() % 2 != 0 {
        eprintln!("odd-length hex token");
        std::process::exit(2);
    }
    let mut result = Vec::with_capacity(token.len() / 2);
    for pair in token.chunks(2) {
        let hi = match hex_digit(pair[0]) {
            Some(value) => value,
            None => {
                eprintln!("bad hex digit");
                std::process::exit(2);
            }
        };
        let lo = match hex_digit(pair[1]) {
            Some(value) => value,
            None => {
                eprintln!("bad hex digit");
                std::process::exit(2);
            }
        };
        result.push((hi << 4) | lo);
    }
    result
}

fn append_hex(out: &mut Vec<u8>, bytes: &[u8]) {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    for &byte in bytes {
        out.push(DIGITS[(byte >> 4) as usize]);
        out.push(DIGITS[(byte & 0x0f) as usize]);
    }
}

fn append_result(out: &mut Vec<u8>, result: Result<Proof, (i32, &'static str)>) {
    match result {
        Err((code, message)) => {
            out.extend_from_slice(format!("twp err code={} msg={}\n", code, message).as_bytes());
        }
        Ok(proof) => {
            out.extend_from_slice(format!("twp ok ts={} pub=", proof.timestamp).as_bytes());
            append_hex(out, &proof.public_key);
            out.extend_from_slice(b" sig=");
            append_hex(out, &proof.signature);
            out.push(b'\n');
        }
    }
}

fn main() {
    let mut args = std::env::args_os().skip(1);
    let path = match args.next() {
        Some(path) => path,
        None => {
            eprintln!("usage: ton_wallet_ownership_proof_probe <script.txt>");
            std::process::exit(2);
        }
    };
    let script = match std::fs::read(&path) {
        Ok(script) => script,
        Err(error) => {
            eprintln!("cannot read {:?}: {}", path, error);
            std::process::exit(2);
        }
    };

    let mut out: Vec<u8> = Vec::new();
    for raw_line in script.split(|c| *c == b'\n') {
        let line = trim_line(raw_line);
        if line.is_empty() || line[0] == b'#' {
            continue;
        }
        let tokens = split_tokens(line);
        match tokens[0] {
            b"twp" => {
                if tokens.len() != 4 {
                    eprintln!("bad twp command");
                    std::process::exit(2);
                }
                let proof = ApiProof {
                    public_key: decode_hex(tokens[1]),
                    timestamp: parse_i32(tokens[2]),
                    signature: decode_hex(tokens[3]),
                };
                append_result(&mut out, Proof::get_ton_wallet_ownership_proof(Some(proof)));
            }
            b"twpnull" => {
                if tokens.len() != 1 {
                    eprintln!("bad twpnull command");
                    std::process::exit(2);
                }
                append_result(&mut out, Proof::get_ton_wallet_ownership_proof(None));
            }
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }

    std::io::stdout().write_all(&out).unwrap();
}