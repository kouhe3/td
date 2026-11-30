//! `td/mtproto/TcpTransport.cpp`, the `ObfuscatedTransport` half, over a
//! scripted RNG.
//!
//! The only non-determinism in the .cpp is `td::Random`; the oracle probe
//! replaces it with the xorshift64 stream below, and this module consumes the
//! same stream byte for byte. What remains is pure state:
//!
//!   * the 64-byte header/rejection loop (`try_cnt < 10`, `0xef` first byte,
//!     seven forbidden first ints, a zero second int) and TLS emulation that
//!     skips every check;
//!   * magic `dddddddd`/`eeeeeeee` at 56..60 and `dc_id` as a native int16 at
//!     60..62; the pending wire header is `plain[0..56] || AES-CTR(plain)[56..64]`
//!     (the first 56 bytes go out in the clear, the tag is encrypted);
//!   * output keys from the plaintext header (`key = h[8..40]`, `iv = h[40..56]`),
//!     incoming keys from `reverse(h)` (`key = reverse(h[24..56])`,
//!     `iv = reverse(h[8..24])`), both mixed with the proxy secret through
//!     SHA-256 when one is present;
//!   * the 4-byte length field counts the random padding (`size|1<<31` for a
//!     quick ack), the payload is encrypted with one continuous CTR stream that
//!     already consumed the 64 header bytes;
//!   * TLS records: `17 03 03 <be16 len>`, the very first record also carries
//!     `14 03 03 00 01 01`, splitting every `MAX_TLS_PACKET_LENGTH - header`
//!     (2878 by default) with the pending header only in the first record;
//!   * reading: TLS records are stripped, the stream is CTR-decrypted, then the
//!     4-byte framing runs (short stream -> that size back, bit31 -> quick ack,
//!     otherwise the whole packet).

#![allow(dead_code)]

use aes::Aes256;
use ctr::cipher::{KeyIvInit, StreamCipher, StreamCipherSeek};
use sha2::{Digest, Sha256};

type Aes256Ctr = ctr::Ctr128BE<Aes256>;

pub const MAX_TLS_PACKET_LENGTH: usize = 2878;

pub const MAGIC_PADDED: u32 = 0xdddddddd;
pub const MAGIC_PLAIN: u32 = 0xeeeeeeee;

/// A deterministic byte source replacing `td::Random::secure_bytes`: either the
/// xorshift64 stream or an exact byte queue supplied by the script.
pub enum Rng {
    Xor(u64),
    Fixed { data: Vec<u8>, pos: usize },
}

impl Rng {
    pub fn new(seed: u64) -> Rng {
        Rng::Xor(if seed == 0 { 1 } else { seed })
    }

    pub fn fixed(data: Vec<u8>) -> Rng {
        Rng::Fixed { data, pos: 0 }
    }

    fn take(&mut self, len: usize) -> Vec<u8> {
        match self {
            Rng::Fixed { data, pos } => {
                assert!(*pos + len <= data.len(), "random stream exhausted");
                let out = data[*pos..*pos + len].to_vec();
                *pos += len;
                out
            }
            Rng::Xor(state) => {
                let mut out = Vec::with_capacity(len);
                for _ in 0..len {
                    let mut x = *state;
                    x ^= x << 13;
                    x ^= x >> 7;
                    x ^= x << 17;
                    *state = x;
                    out.push((x & 0xff) as u8);
                }
                out
            }
        }
    }

    pub fn bytes(&mut self, len: usize) -> Vec<u8> {
        self.take(len)
    }

    /// `Random::secure_uint32`: four `secure_bytes` bytes, little-endian.
    pub fn u32_le(&mut self) -> u32 {
        let bytes = self.bytes(4);
        u32::from_le_bytes([bytes[0], bytes[1], bytes[2], bytes[3]])
    }
}

struct CtrState {
    cipher: Aes256Ctr,
    offset: usize,
}

impl CtrState {
    fn new(key: &[u8], iv: &[u8]) -> CtrState {
        CtrState {
            cipher: Aes256Ctr::new_from_slices(key, iv).expect("32-byte key, 16-byte iv"),
            offset: 0,
        }
    }

    fn apply(&mut self, data: &mut [u8]) {
        self.cipher.seek(self.offset as u64);
        self.cipher.apply_keystream(data);
        self.offset += data.len();
    }
}

fn fix_key(key: &mut [u8; 32], proxy_secret: &[u8]) {
    if !proxy_secret.is_empty() {
        let mut hasher = Sha256::new();
        hasher.update(&key[..]);
        hasher.update(proxy_secret);
        key.copy_from_slice(&hasher.finalize());
    }
}

/// `ProxySecret` accessors, from the raw secret bytes.
fn use_random_padding(secret: &[u8]) -> bool {
    secret.len() >= 17
}

fn emulate_tls(secret: &[u8]) -> bool {
    secret.len() >= 17 && secret[0] == 0xee
}

fn proxy_secret_part(secret: &[u8]) -> Vec<u8> {
    if secret.len() >= 17 {
        secret[1..17].to_vec()
    } else {
        secret.to_vec()
    }
}

const FORBIDDEN_FIRST_INTS: [u32; 7] = [
    0x44414548, // "HEAD"
    0x54534f50, // "POST"
    0x20544547, // "GET "
    0x4954504f, // "OPTI"
    0xdddddddd,
    0xeeeeeeee,
    0x02010316,
];

pub struct ObfuscatedTransport {
    dc_id: i16,
    secret: Vec<u8>,
    rng: Rng,
    padding: bool,
    tls: bool,
    /// Plaintext header with magic/dc written in (bytes 56..64 are plaintext here).
    plain_header: Vec<u8>,
    /// Pending wire header (`plain[0..56] || ciphertext[56..64]`), empty once sent.
    header: Vec<u8>,
    output_state: CtrState,
    in_state: CtrState,
    /// Test-side counterparty state: encrypts the incoming packets this probe
    /// builds, while `in_state` only ever decrypts what the transport reads.
    in_encrypt: CtrState,
    in_key: [u8; 32],
    in_iv: [u8; 16],
    output_key: [u8; 32],
    output_iv: [u8; 16],
    is_first_tls_packet: bool,
    output: Vec<u8>,
    input_raw: Vec<u8>,
    decrypted: Vec<u8>,
    input_closed: bool,
}

impl ObfuscatedTransport {
    pub fn init(dc_id: i16, secret: Vec<u8>, seed: u64) -> ObfuscatedTransport {
        ObfuscatedTransport::init_with_rng(dc_id, secret, Rng::new(seed))
    }

    pub fn init_fixed(dc_id: i16, secret: Vec<u8>, stream: Vec<u8>) -> ObfuscatedTransport {
        ObfuscatedTransport::init_with_rng(dc_id, secret, Rng::fixed(stream))
    }

    fn init_with_rng(dc_id: i16, secret: Vec<u8>, mut rng: Rng) -> ObfuscatedTransport {
        let padding = use_random_padding(&secret);
        let tls = emulate_tls(&secret);
        let proxy_secret = proxy_secret_part(&secret);

        let mut plain_header;
        let mut try_cnt = 0;
        loop {
            try_cnt += 1;
            assert!(try_cnt < 10, "too many attempts to generate an obfuscated header");
            plain_header = rng.bytes(64);
            if tls {
                break;
            }
            if plain_header[0] == 0xef {
                continue;
            }
            let first_int = u32::from_le_bytes([
                plain_header[0],
                plain_header[1],
                plain_header[2],
                plain_header[3],
            ]);
            if FORBIDDEN_FIRST_INTS.contains(&first_int) {
                continue;
            }
            let second_int = u32::from_le_bytes([
                plain_header[4],
                plain_header[5],
                plain_header[6],
                plain_header[7],
            ]);
            if second_int == 0 {
                continue;
            }
            break;
        }

        let magic = if padding { MAGIC_PADDED } else { MAGIC_PLAIN };
        plain_header[56..60].copy_from_slice(&magic.to_le_bytes());
        if dc_id != 0 {
            plain_header[60..62].copy_from_slice(&dc_id.to_le_bytes());
        }

        let mut rheader = plain_header.clone();
        rheader.reverse();

        let mut in_key = [0u8; 32];
        in_key.copy_from_slice(&rheader[8..40]);
        fix_key(&mut in_key, &proxy_secret);
        let mut in_iv = [0u8; 16];
        in_iv.copy_from_slice(&rheader[40..56]);
        let in_state = CtrState::new(&in_key, &in_iv);
        let in_encrypt = CtrState::new(&in_key, &in_iv);

        let mut output_key = [0u8; 32];
        output_key.copy_from_slice(&plain_header[8..40]);
        fix_key(&mut output_key, &proxy_secret);
        let mut output_iv = [0u8; 16];
        output_iv.copy_from_slice(&plain_header[40..56]);
        let mut output_state = CtrState::new(&output_key, &output_iv);

        // The wire header encrypts all 64 bytes, then keeps only the encrypted
        // tail: `plain[0..56] || ciphertext[56..64]`.
        let mut encrypted_header = plain_header.clone();
        output_state.apply(&mut encrypted_header);
        let mut header = plain_header[..56].to_vec();
        header.extend_from_slice(&encrypted_header[56..64]);

        ObfuscatedTransport {
            dc_id,
            secret,
            rng,
            padding,
            tls,
            plain_header,
            header,
            output_state,
            in_state,
            in_encrypt,
            in_key,
            in_iv,
            output_key,
            output_iv,
            is_first_tls_packet: true,
            output: Vec::new(),
            input_raw: Vec::new(),
            decrypted: Vec::new(),
            input_closed: false,
        }
    }

    pub fn in_key(&self) -> &[u8; 32] {
        &self.in_key
    }

    pub fn in_iv(&self) -> &[u8; 16] {
        &self.in_iv
    }

    pub fn output_key(&self) -> &[u8; 32] {
        &self.output_key
    }

    pub fn output_iv(&self) -> &[u8; 16] {
        &self.output_iv
    }

    pub fn padding(&self) -> bool {
        self.padding
    }

    pub fn tls(&self) -> bool {
        self.tls
    }

    pub fn dc_id(&self) -> i16 {
        self.dc_id
    }

    /// The pending header, i.e. what `header_` holds right after init.
    pub fn pending_header(&self) -> &[u8] {
        &self.header
    }

    pub fn max_prepend_size(&self) -> usize {
        let mut res = 4;
        if self.tls {
            res += 5;
            if self.is_first_tls_packet {
                res += 6;
            }
        }
        res += self.header.len();
        if res & 3 != 0 {
            res += 4 - (res & 3);
        }
        res
    }

    pub fn max_append_size(&self) -> usize {
        15
    }

    /// `write`: prepend the length, append RNG padding, encrypt, emit.
    pub fn write(&mut self, payload: &[u8], quick_ack: bool) {
        let size = payload.len();
        assert!(size % 4 == 0, "message size must be a multiple of 4");
        assert!(size < (1 << 24), "message too big");
        let pad = if self.padding {
            (self.rng.u32_le() % 16) as usize
        } else {
            0
        };
        let mut length = (size + pad) as u32;
        if quick_ack {
            length |= 1u32 << 31;
        }
        let mut packet = Vec::with_capacity(4 + size + pad);
        packet.extend_from_slice(&length.to_le_bytes());
        packet.extend_from_slice(payload);
        if pad != 0 {
            packet.extend_from_slice(&self.rng.bytes(pad));
        }
        self.output_state.apply(&mut packet);
        if self.tls {
            self.do_write_tls(packet);
        } else {
            self.do_write_main(packet);
        }
    }

    fn do_write_main(&mut self, packet: Vec<u8>) {
        if !self.header.is_empty() {
            self.output.extend_from_slice(&self.header);
            self.header.clear();
        }
        self.output.extend_from_slice(&packet);
    }

    fn do_write_tls(&mut self, packet: Vec<u8>) {
        assert!(self.header.len() <= MAX_TLS_PACKET_LENGTH);
        if packet.len() + self.header.len() > MAX_TLS_PACKET_LENGTH {
            let mut rest = &packet[..];
            while !rest.is_empty() {
                let take = std::cmp::min(rest.len(), MAX_TLS_PACKET_LENGTH - self.header.len());
                let chunk = rest[..take].to_vec();
                rest = &rest[take..];
                self.emit_tls_record(chunk);
            }
            return;
        }
        self.emit_tls_record(packet);
    }

    fn emit_tls_record(&mut self, chunk: Vec<u8>) {
        let mut builder = Vec::new();
        if !self.header.is_empty() {
            builder.extend_from_slice(&self.header);
            self.header.clear();
        }
        builder.extend_from_slice(&chunk);
        assert!(builder.len() <= MAX_TLS_PACKET_LENGTH);

        let size = builder.len();
        let mut record = vec![
            0x17,
            0x03,
            0x03,
            ((size >> 8) & 0xff) as u8,
            (size & 0xff) as u8,
        ];
        record.extend_from_slice(&builder);
        if self.is_first_tls_packet {
            self.is_first_tls_packet = false;
            let mut prefixed = vec![0x14, 0x03, 0x03, 0x00, 0x01, 0x01];
            prefixed.extend_from_slice(&record);
            self.output.extend_from_slice(&prefixed);
        } else {
            self.output.extend_from_slice(&record);
        }
    }

    /// New bytes emitted since the last drain.
    pub fn take_output(&mut self) -> Vec<u8> {
        std::mem::take(&mut self.output)
    }

    /// Feed raw (already wire-level) bytes into the receive side.
    pub fn feed(&mut self, bytes: &[u8]) {
        self.input_raw.extend_from_slice(bytes);
    }

    /// Build one incoming packet the way the peer would: length, payload,
    /// deterministic `0xAB + i` padding, CTR with the incoming key, TLS record.
    pub fn build_incoming(&mut self, payload: &[u8], quick_ack: bool, pad: usize) -> Vec<u8> {
        let mut size = (payload.len() + pad) as u32;
        if quick_ack {
            size |= 1u32 << 31;
        }
        let mut packet = Vec::with_capacity(4 + payload.len() + pad);
        packet.extend_from_slice(&size.to_le_bytes());
        packet.extend_from_slice(payload);
        for i in 0..pad {
            packet.push((0xABu8).wrapping_add(i as u8));
        }
        self.in_encrypt.apply(&mut packet);
        let mut wire = Vec::new();
        if self.tls {
            let size = packet.len();
            wire.extend_from_slice(&[
                0x17,
                0x03,
                0x03,
                ((size >> 8) & 0xff) as u8,
                (size & 0xff) as u8,
            ]);
        }
        wire.extend_from_slice(&packet);
        wire
    }

    pub fn plain_header(&self) -> &[u8] {
        &self.plain_header
    }

    pub fn secret(&self) -> &[u8] {
        &self.secret
    }

    fn process_input(&mut self) {
        if self.input_closed {
            self.input_raw.clear();
            return;
        }
        if self.tls {
            loop {
                if self.input_raw.len() < 5 {
                    return;
                }
                if self.input_raw[..3] != [0x17, 0x03, 0x03] {
                    self.input_closed = true;
                    return;
                }
                let len = ((self.input_raw[3] as usize) << 8) | self.input_raw[4] as usize;
                if self.input_raw.len() < 5 + len {
                    return;
                }
                let mut record = self.input_raw[5..5 + len].to_vec();
                self.in_state.apply(&mut record);
                self.decrypted.extend_from_slice(&record);
                self.input_raw.drain(..5 + len);
            }
        } else {
            let mut data = std::mem::take(&mut self.input_raw);
            self.in_state.apply(&mut data);
            self.decrypted.extend_from_slice(&data);
        }
    }

    /// `read_next`: returns `(result_ok, size_or_expected, message, quick_ack)`.
    pub fn read_next(&mut self) -> (usize, Vec<u8>, u32) {
        self.process_input();
        let available = self.decrypted.len();
        if available < 4 {
            return (4, Vec::new(), 0);
        }
        let data_size = u32::from_le_bytes([
            self.decrypted[0],
            self.decrypted[1],
            self.decrypted[2],
            self.decrypted[3],
        ]);
        if data_size & (1u32 << 31) != 0 {
            self.decrypted.drain(..4);
            return (0, Vec::new(), data_size);
        }
        let total = data_size as usize + 4;
        if available < total {
            return (total, Vec::new(), 0);
        }
        let message = self.decrypted[4..total].to_vec();
        self.decrypted.drain(..total);
        (0, message, 0)
    }
}