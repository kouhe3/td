//! Reproduce the td::Binlog write path, plaintext and AES-256-CTR encrypted.
//!
//! Frame (tddb/td/db/binlog/BinlogEvent.h:52-54), all little endian:
//!   [size:u32][id:u64][type:i32][flags:i32][extra:u64][data:size-32][crc32:u32]
//! `size` counts the whole frame including the trailing crc, `extra` is always 0
//! (BinlogEvent::create_raw stores a constant 0 there), and the crc is td::crc32
//! -- zlib's -- over the first `size - 4` bytes (BinlogEvent.cpp:66-70).
//!
//! Writer rules taken from Binlog.cpp / BinlogEvent.cpp:
//!   * `add`      -> frame(id = ++last_event_id, type, flags = 0, data)
//!   * `rewrite`  -> frame(id = *target*, type, flags = Rewrite (1), data); the
//!                   returned sequence number is burned in the id counter but is
//!                   never written, so it does not survive a reopen
//!   * `erase`    -> frame(id = target, type = Empty (-2), flags = 1, data empty)
//!   * `erase_batch` uses next_event_id(0) (returns last+1, counter unchanged)
//!                   and then burns one id per erased event
//!   * `add_event` LOG(FATAL)s when `size % 4 != 0` (Binlog.cpp:232), so a raw
//!                   payload length must be a multiple of 4; this side refuses
//!                   the same commands the oracle refuses
//!   * events are buffered (tier-1 `buffer_writer_`) and only `flush`/`sync`/
//!                   `close` push them to the file; `lazy_flush` flushes once the
//!                   buffer passes 1 << 14 bytes. Flush boundaries never change
//!                   the bytes, only how much of them is on disk at a given moment
//!   * `last_event_id` after a reopen is rebuilt by replay alone, and the replay
//!                   only counts *appended* events (BinlogEventsProcessor.cpp:17-58):
//!                   a rewrite keeps the target id, an erase drops it, and both
//!                   burn sequences that are lost -- so the counter can go
//!                   backwards across a reopen. A `Rewrite` frame whose target is
//!                   bigger than everything seen so far is appended as a live
//!                   event *with the flag still set*, while a service frame
//!                   (negative type) is skipped without touching the counter.
//!                   Writing through the processor does not move the counter
//!                   itself: `Binlog::last_event_id_` is a separate member.
//!   * the file is NOT append-only: `Binlog::add_event` reindexes once the file
//!                   passes 50 KiB with a 5:1 dead ratio (100 KiB at 4:1, 300 KiB
//!                   at 3:1, 500 KiB at 2:1), and `do_reindex` rewrites `path` as
//!                   the live set only -- each surviving frame keeps its original
//!                   raw bytes, so a reindex of a rewrite still says flags = 1.
//!                   The counters that trigger it are `fd_size_` (all bytes of
//!                   the current generation, buffered ones included) and
//!                   `total_raw_events_size_` (live frames only).
//!   * `Binlog::init` regenerates an existing *plaintext* file when it is
//!                   opened with a non-empty key: `db_key_used_` stays false
//!                   through the load, so init calls `do_reindex()`, which
//!                   installs a `-3` header and re-encrypts the live set. That
//!                   is only reachable with `--keep` (the default run destroys
//!                   the file first). Reopening the result with the same key
//!                   finds `db_key_used_ == true` and writes nothing, so the
//!                   file is byte-for-byte unchanged by the second reopen.
//!
//! Encryption -- `--key raw` (`DbKey::raw_key("cucumber")`) or a script
//! `change_key raw <hex>`:
//!   * a fresh file opened with a key is reindexed by `Binlog::init`, so the file
//!                   starts with one plaintext header event: id 0, type -3,
//!                   flags 0, data `[flags:u32 = 0][TL string key_salt (32B)]
//!                   [TL string iv (16B)][TL string key_hash (32B)]`, 96 bytes
//!                   (frame 128). `key = PBKDF2-HMAC-SHA256(db_key, key_salt, 2,
//!                   32)` for a raw key and `key_hash = HMAC-SHA256(key,
//!                   "cucumbers everywhere")`, both from tl_helpers'
//!                   `BEGIN/END_STORE_FLAGS` + `store(string)`.
//!   * everything after the header is AES-256-CTR ciphertext: the counter starts
//!                   at `iv` (128-bit big endian) and runs on across frame *and*
//!                   flush boundaries, because `AesCtrByteFlow::loop` encrypts
//!                   whatever is ready and advances the output by the same size
//!                   (partial blocks included).
//!   * `change_key` and an init regenerate draw a new salt and iv; the automatic
//!                   reindex (`add_event`) keeps the header's key_salt and only
//!                   draws a fresh iv (`reset_encryption` reuses
//!                   `aes_ctr_key_salt_`), then re-emits the live frames,
//!                   re-encrypted from keystream offset 0.
//!   * opening an encrypted file with `DbKey::empty()` is `WrongPassword`
//!                   (`Binlog::init` fails before reaching the reindex branch), and
//!                   a wrong key fails the `key_hash` check the same way.
//!   * salt and iv are random per run (`Random::secure_bytes` in TDLib,
//!                   `BCryptGenRandom` here), so two encrypted files are never
//!                   byte equal. This side is judged by td's own decoder reading
//!                   the ciphertext it wrote, not by comparing bytes.
//!
//! Narration is identical to tools/fixtures/binlog_write_probe.cpp and the probe
//! must leave the same *plaintext* bytes behind; in plaintext mode that means the
//! very same file.
//!
//! `bulk <count> <type> <hexdata>` is `count` identical `add`s narrated once
//! (`bulk n=… first=… datalen=… nextid=…`), so a few-hundred-event corpus stays
//! a few hundred script lines.
//!
//! Migration -- `--key <spec>` / `--old-key <spec>`, where `spec` is `empty` |
//! `raw` (= `DbKey::raw_key("cucumber")`, the historical `--key raw`) |
//! `raw:<hex>`. The pair is `Binlog::init`'s `db_key`/`old_db_key`:
//!   * a `-3` header whose `key_hash` matches the new key is *used*
//!                   (`db_key_used_ = true`), so init writes nothing and a
//!                   reopen with the same key leaves the file byte identical;
//!   * a header that only matches `old_db_key` is read with the old-derived
//!                   key but never sets `db_key_used_`, so init regenerates the
//!                   file from the live set under the new key (fresh salt and
//!                   iv, `change_key` migration);
//!   * `db_key` empty + `old_db_key` matching an encrypted file is the same
//!                   branch through `(db_key_.is_empty() && encryption_type_ !=
//!                   None)` and the file is regenerated as plaintext;
//!   * neither key matching is `Wrong password`: this side prints the same
//!                   `init failed code=-1037284 message=Wrong password` line as
//!                   the oracle (Binlog.h:48's `Error::WrongPassword`) and exits
//!                   3, mirroring the C++ probe's normalised exit code.
//!
//! Usage: binlog_write_probe [--key <spec>] [--old-key <spec>] [--keep] <script.txt> <out_binlog>

use std::env;
use std::fs::{self, File};
use std::io::{Seek, SeekFrom, Write};
use std::process::ExitCode;

use sha2::{Digest, Sha256};

#[allow(dead_code)]
#[path = "../binlog_format.rs"]
mod binlog_format;
#[allow(dead_code)]
#[path = "../binlog_crypto.rs"]
mod binlog_crypto;

use binlog_crypto::{
    apply_keystream, derive_key, key_hash, secure_bytes, Header, IV_SIZE, SERVICE_AES_CTR_ENCRYPTION,
};
use binlog_format::{
    create_raw, from_hex, store_tl_string, u32_at, u64_at, DEFAULT_KEY, FLAG_REWRITE, HEADER_SIZE,
    LAZY_FLUSH_THRESHOLD, MIN_SIZE, REINDEX_LEVELS, SERVICE_EMPTY, TAIL_SIZE,
};

const DATA_PREVIEW: usize = 32;

fn to_hex(data: &[u8], limit: usize) -> String {
    let shown = data.len().min(limit);
    let mut out = String::with_capacity(shown * 2 + 2);
    for byte in &data[..shown] {
        out.push_str(&format!("{byte:02x}"));
    }
    if shown < data.len() {
        out.push_str("..");
    }
    if out.is_empty() {
        out.push('-');
    }
    out
}

/// A frame plus the parsed fields, exactly as `BinlogEvent` holds them.
#[derive(Clone)]
struct LogEvent {
    id: u64,
    event_type: i32,
    flags: i32,
    data: Vec<u8>,
    raw: Vec<u8>,
}

fn make_event(id: u64, event_type: i32, flags: i32, data: &[u8]) -> LogEvent {
    LogEvent {
        id,
        event_type,
        flags,
        data: data.to_vec(),
        raw: create_raw(id, event_type, flags, data),
    }
}

/// Frame walk of a plaintext binlog; stops at the first incomplete frame.
fn walk_frames(bytes: &[u8]) -> (Vec<LogEvent>, usize) {
    let mut events = Vec::new();
    let mut offset = 0;
    while offset + 4 <= bytes.len() {
        let size = u32_at(bytes, offset) as usize;
        if size < MIN_SIZE || offset + size > bytes.len() {
            break;
        }
        events.push(LogEvent {
            id: u64_at(bytes, offset + 4),
            event_type: u32_at(bytes, offset + 12) as i32,
            flags: u32_at(bytes, offset + 16) as i32,
            data: bytes[offset + HEADER_SIZE..offset + size - TAIL_SIZE].to_vec(),
            raw: bytes[offset..offset + size].to_vec(),
        });
        offset += size;
    }
    (events, offset)
}

struct Entry {
    /// `event_id * 2 + was_deleted`, the processor's ordering key
    fixed: u64,
    event: LogEvent,
    deleted: bool,
}

/// `detail::BinlogEventsProcessor`: the live set the replay keeps, plus the
/// counters that decide when the writer reindexes.
#[derive(Default)]
struct Processor {
    entries: Vec<Entry>,
    total_events: usize,
    empty_events: usize,
    last_event_id: u64,
    total_raw: usize,
}

impl Processor {
    fn back(&self) -> Option<u64> {
        self.entries.last().map(|entry| entry.fixed)
    }

    /// `BinlogEventsProcessor::do_event`.
    fn add(&mut self, event: LogEvent) -> Result<(), String> {
        let fixed = event.id.wrapping_mul(2);
        let is_rewrite = event.flags & FLAG_REWRITE != 0;
        if is_rewrite && self.back().is_some_and(|back| back >= fixed) {
            let position = self
                .entries
                .iter()
                .position(|entry| entry.fixed == fixed)
                .ok_or_else(|| format!("Ignore rewrite log event id={} type={}", event.id, event.event_type))?;
            self.total_raw -= self.entries[position].event.raw.len();
            if event.event_type == SERVICE_EMPTY {
                self.entries[position].fixed = fixed + 1;
                self.entries[position].deleted = true;
                self.empty_events += 1;
            } else {
                // the folded copy loses the flag, but `raw` keeps the written bytes
                let mut folded = event;
                folded.flags &= !FLAG_REWRITE;
                self.total_raw += folded.raw.len();
                self.entries[position] = Entry {
                    fixed,
                    event: folded,
                    deleted: false,
                };
            }
        } else if event.event_type < 0 {
            // service frames are written but never replayed
        } else {
            if self.back().is_some_and(|back| back >= fixed) {
                return Err(format!("out of order event id={}", event.id));
            }
            self.last_event_id = event.id;
            self.total_raw += event.raw.len();
            self.total_events += 1;
            self.entries.push(Entry {
                fixed,
                event,
                deleted: false,
            });
        }
        if self.total_events > 10 && self.empty_events * 4 > self.total_events * 3 {
            self.compactify();
        }
        Ok(())
    }

    fn compactify(&mut self) {
        self.entries.retain(|entry| !entry.deleted);
        self.total_events = self.entries.len();
        self.empty_events = 0;
    }

    fn live(&self) -> impl Iterator<Item = &LogEvent> {
        self.entries.iter().filter(|entry| !entry.deleted).map(|entry| &entry.event)
    }
}

fn load(bytes: &[u8]) -> Result<Processor, String> {
    let (frames, _) = walk_frames(bytes);
    let mut processor = Processor::default();
    for event in frames {
        processor.add(event)?;
    }
    Ok(processor)
}

struct Writer {
    path: String,
    file: Option<File>,
    buffer: Vec<u8>,
    processor: Processor,
    /// `Binlog::last_event_id_`, which only a reopen resynchronises from the
    /// processor -- writing through the processor does not move this counter, so
    /// the rewrite-of-a-future-id quirk cannot drag the sequence number forward
    last_event_id: u64,
    /// all bytes of the current file generation, buffered ones included
    fd_size: usize,
    need_sync: bool,
    /// `DbKey` in use; `None` is `DbKey::empty()` and means plaintext
    key: Option<Vec<u8>>,
    /// `Binlog::old_db_key_`: only consulted when the `-3` header does not
    /// match `key`, and a match through it never sets `db_key_used_`
    old_key: Option<Vec<u8>>,
    header: Option<Header>,
    /// PBKDF2 of `key` under `header.salt`, cached for the whole generation
    derived: Option<[u8; 32]>,
    /// ciphertext bytes written since the header, i.e. the keystream position
    cipher_offset: usize,
}

impl Writer {
    /// `keep` is `--keep`: it skips `Binlog::destroy`, so the file already on
    /// disk is loaded instead of replaced (the only way to reach init's
    /// regenerate branch for a plaintext file opened with a key).
    fn open(
        path: &str,
        key: Option<Vec<u8>>,
        old_key: Option<Vec<u8>>,
        keep: bool,
    ) -> Result<Self, String> {
        if !keep {
            let _ = fs::remove_file(format!("{path}.new"));
            let _ = fs::remove_file(path);
        }
        let mut writer = Writer {
            path: path.to_owned(),
            file: None,
            buffer: Vec::new(),
            processor: Processor::default(),
            last_event_id: 0,
            fd_size: 0,
            need_sync: false,
            key,
            old_key,
            header: None,
            derived: None,
            cipher_offset: 0,
        };
        writer.reopen()?;
        Ok(writer)
    }

    fn next_event_id(&mut self) -> u64 {
        self.last_event_id += 1;
        self.last_event_id
    }

    fn reopen(&mut self) -> Result<(), String> {
        if self.file.is_some() {
            self.close()?;
        }
        // `Binlog::init` opens the file before it loads it, so the reindex that
        // installs encryption on a fresh file has somewhere to write.
        let file = File::options()
            .read(true)
            .write(true)
            .create(true)
            .truncate(false)
            .open(&self.path)
            .map_err(|error| format!("open {}: {error}", self.path))?;
        self.file = Some(file);
        if let Err(error) = self.load_file() {
            // `Binlog::init` closes the binlog before reporting WrongPassword
            self.file = None;
            self.header = None;
            self.derived = None;
            return Err(error);
        }
        self.file
            .as_mut()
            .ok_or_else(|| "reopen lost the fd".to_owned())?
            .seek(SeekFrom::End(0))
            .map_err(|error| format!("seek: {error}"))?;
        Ok(())
    }

    /// Read the file, verify or install the header, replay it and resync.
    fn load_file(&mut self) -> Result<(), String> {
        let bytes = fs::read(&self.path).unwrap_or_default();
        let (raw_frames, _) = walk_frames(&bytes);
        let mut header = None;
        let mut body_start = 0;
        if let Some(first) = raw_frames.first() {
            if first.id == 0 && first.event_type == SERVICE_AES_CTR_ENCRYPTION {
                header = Some(Header::parse(&first.data).ok_or_else(|| "bad encryption header".to_owned())?);
                body_start = first.raw.len();
            }
        }
        let body = &bytes[body_start..];
        self.derived = None;
        let mut generate = false;
        match (&self.key, &header) {
            (Some(key), Some(found)) => {
                let derived = derive_key(key, &found.salt);
                if key_hash(&derived)[..] == found.hash[..] {
                    // `db_key_used_ = true`: init leaves the file alone
                    self.derived = Some(derived);
                } else if let Some(old_key) = &self.old_key {
                    // The `old_db_key_` fallback decrypts the body but does not
                    // set `db_key_used_`, so init regenerates under `key`.
                    let old_derived = derive_key(old_key, &found.salt);
                    if key_hash(&old_derived)[..] != found.hash[..] {
                        return Err("Wrong password".to_owned());
                    }
                    self.derived = Some(old_derived);
                    generate = true;
                } else {
                    return Err("Wrong password".to_owned());
                }
            }
            (Some(_), None) => generate = true,
            (None, Some(found)) => {
                // `db_key_` is empty, so the header can only be read through
                // `old_db_key_`; a success never sets `db_key_used_` and init's
                // `db_key_.is_empty() && encryption_type_ != None` regenerates
                // the file as plaintext.
                let old_key = self.old_key.as_ref().ok_or_else(|| "Wrong password".to_owned())?;
                let old_derived = derive_key(old_key, &found.salt);
                if key_hash(&old_derived)[..] != found.hash[..] {
                    return Err("Wrong password".to_owned());
                }
                self.derived = Some(old_derived);
                generate = true;
            }
            (None, None) => {}
        }
        let plain = match (&self.derived, &header) {
            (Some(derived), Some(found)) => {
                let mut plain = body.to_vec();
                apply_keystream(&mut plain, derived, &found.iv, 0)?;
                plain
            }
            _ => body.to_vec(),
        };
        let processor = load(&plain)?;
        for event in processor.live() {
            println!(
                "replay id={} type={} flags={} datalen={} data={}",
                event.id,
                event.event_type,
                event.flags,
                event.data.len(),
                to_hex(&event.data, DATA_PREVIEW)
            );
        }
        self.buffer.clear();
        self.last_event_id = processor.last_event_id;
        self.processor = processor;
        self.header = header;
        self.fd_size = bytes.len();
        self.cipher_offset = if self.header.is_some() { bytes.len() - body_start } else { 0 };
        if generate {
            self.write_generation(true)?;
        }
        Ok(())
    }

    fn flush(&mut self) -> Result<(), String> {
        if self.buffer.is_empty() {
            return Ok(());
        }
        let mut chunk = std::mem::take(&mut self.buffer);
        if let (Some(derived), Some(header)) = (&self.derived, &self.header) {
            apply_keystream(&mut chunk, derived, &header.iv, self.cipher_offset)?;
            self.cipher_offset += chunk.len();
        }
        let file = self.file.as_mut().ok_or_else(|| "flush without an open binlog".to_owned())?;
        file.write_all(&chunk).map_err(|error| format!("write: {error}"))?;
        self.need_sync = true;
        Ok(())
    }

    fn sync(&mut self) -> Result<(), String> {
        self.flush()?;
        if self.need_sync {
            if let Some(file) = self.file.as_mut() {
                file.sync_all().map_err(|error| format!("sync: {error}"))?;
            }
            self.need_sync = false;
        }
        Ok(())
    }

    fn lazy_flush(&mut self) -> Result<(), String> {
        if self.buffer.len() > LAZY_FLUSH_THRESHOLD {
            self.flush()?;
        }
        Ok(())
    }

    fn close(&mut self) -> Result<(), String> {
        if self.file.is_none() {
            return Ok(());
        }
        self.sync()?;
        self.file = None;
        Ok(())
    }

    /// `Binlog::add_event`: buffer the frame, feed the processor, then let the
    /// dead-ratio rule decide whether the whole file gets regenerated.
    fn add_frame(&mut self, event: LogEvent) -> Result<(), String> {
        self.buffer.extend_from_slice(&event.raw);
        self.fd_size += event.raw.len();
        self.processor.add(event)?;
        self.lazy_flush()?;
        let fd_size = self.fd_size as i64;
        let total = self.processor.total_raw as i64;
        let reindex = REINDEX_LEVELS
            .iter()
            .any(|&(min_size, rate)| fd_size > min_size && fd_size / rate > total);
        if reindex {
            self.write_generation(false)?;
        }
        Ok(())
    }

    /// `Binlog::change_key`: swap the key and regenerate the file.
    fn change_key(&mut self, key: Option<Vec<u8>>) -> Result<(), String> {
        self.key = key;
        self.write_generation(true)
    }

    /// `Binlog::do_reindex`: flush, then regenerate `path` from the live set.
    /// `fresh_salt` models the `aes_ctr_key_salt_ = string()` that precedes an
    /// init/`change_key` reindex; an automatic reindex keeps the salt and only
    /// draws a fresh iv (`reset_encryption`).
    fn write_generation(&mut self, fresh_salt: bool) -> Result<(), String> {
        self.flush()?;
        let mut out = Vec::new();
        let mut header = None;
        let mut derived = None;
        if let Some(key) = &self.key {
            let (new_header, new_derived) = match (&self.header, fresh_salt) {
                (Some(old), false) => {
                    let salt = old.salt.clone();
                    let iv = secure_bytes(IV_SIZE)?;
                    let value = derive_key(key, &salt);
                    let hash = key_hash(&value).to_vec();
                    (Header { salt, iv, hash }, value)
                }
                _ => Header::generate(key)?,
            };
            out.extend_from_slice(&create_raw(0, SERVICE_AES_CTR_ENCRYPTION, 0, &new_header.encode()));
            header = Some(new_header);
            derived = Some(new_derived);
        }
        let mut body = Vec::with_capacity(self.processor.total_raw);
        for event in self.processor.live() {
            body.extend_from_slice(&event.raw);
        }
        if let (Some(fresh_key), Some(fresh)) = (&derived, &header) {
            apply_keystream(&mut body, fresh_key, &fresh.iv, 0)?;
        }
        let cipher_offset = body.len();
        out.extend_from_slice(&body);
        let file = self.file.as_mut().ok_or_else(|| "reindex without an open binlog".to_owned())?;
        file.set_len(0).map_err(|error| format!("truncate: {error}"))?;
        file.seek(SeekFrom::Start(0)).map_err(|error| format!("seek: {error}"))?;
        file.write_all(&out).map_err(|error| format!("write: {error}"))?;
        self.need_sync = true;
        self.fd_size = out.len();
        self.cipher_offset = if header.is_some() { cipher_offset } else { 0 };
        self.header = header;
        self.derived = derived;
        Ok(())
    }
}

fn print_summary(path: &str) -> Result<(), String> {
    let bytes = fs::read(path).unwrap_or_default();
    // An encrypted binlog ends where its first frame ends: everything after that
    // is ciphertext under a random iv, so a frame walk and a hash are meaningless.
    if bytes.len() >= MIN_SIZE {
        let size = u32_at(&bytes, 0) as usize;
        if (MIN_SIZE..=bytes.len()).contains(&size) && u32_at(&bytes, 12) as i32 == SERVICE_AES_CTR_ENCRYPTION {
            println!("summary encrypted size={}", bytes.len());
            return Ok(());
        }
    }
    let (frames, consumed) = walk_frames(&bytes);
    let digest = Sha256::digest(&bytes);
    let mut hex = String::with_capacity(64);
    for byte in digest {
        hex.push_str(&format!("{byte:02x}"));
    }
    println!(
        "summary frames={} size={} sha256={} leftover={}",
        frames.len(),
        bytes.len(),
        hex,
        bytes.len() - consumed
    );
    Ok(())
}

fn fail(what: &str, line: &str) -> ExitCode {
    eprintln!("binlog_write_probe: {what} in line {line}");
    ExitCode::from(2)
}

/// `td::Binlog::Error::WrongPassword` (Binlog.h:48), the code `Binlog::init`
/// puts in the `Status` it returns for a header neither key opens.
const WRONG_PASSWORD_CODE: i32 = -1037284;

/// `empty` | `raw` (= raw_key("cucumber")) | `raw:<hex>`: the --key/--old-key
/// grammar, the same one tools/fixtures/binlog_write_probe.cpp parses.
fn parse_key_spec(spec: &str) -> Option<Option<Vec<u8>>> {
    if spec == "empty" {
        return Some(None);
    }
    if spec == "raw" {
        return Some(Some(DEFAULT_KEY.to_vec()));
    }
    spec.strip_prefix("raw:").and_then(from_hex).map(Some)
}

fn main() -> ExitCode {
    let args: Vec<String> = env::args().collect();
    let mut index = 1;
    let mut key: Option<Vec<u8>> = None;
    let mut old_key: Option<Vec<u8>> = None;
    let mut keep = false;
    while index < args.len() {
        if (args[index] == "--key" || args[index] == "--old-key") && index + 1 < args.len() {
            let parsed = match parse_key_spec(&args[index + 1]) {
                Some(parsed) => parsed,
                None => {
                    eprintln!(
                        "Usage: binlog_write_probe [--key <spec>] [--old-key <spec>] [--keep] <script.txt> <out_binlog>"
                    );
                    eprintln!("  spec = empty | raw | raw:<hex>");
                    return ExitCode::from(2);
                }
            };
            if args[index] == "--key" {
                key = parsed;
            } else {
                old_key = parsed;
            }
            index += 2;
        } else if args[index] == "--keep" {
            keep = true;
            index += 1;
        } else {
            break;
        }
    }
    if args.len() - index != 2 {
        eprintln!(
            "Usage: binlog_write_probe [--key <spec>] [--old-key <spec>] [--keep] <script.txt> <out_binlog>"
        );
        eprintln!("  spec = empty | raw | raw:<hex>");
        return ExitCode::from(2);
    }
    let script_path = &args[index];
    let out_path = &args[index + 1];

    let mut writer = match Writer::open(out_path, key, old_key, keep) {
        Ok(writer) => writer,
        Err(error) => {
            if error == "Wrong password" {
                println!("init failed code={WRONG_PASSWORD_CODE} message=Wrong password");
                return ExitCode::from(3);
            }
            eprintln!("binlog_write_probe: init failed: {error}");
            return ExitCode::from(2);
        }
    };
    let script = match fs::read_to_string(script_path) {
        Ok(script) => script,
        Err(error) => {
            eprintln!("binlog_write_probe: cannot read {script_path}: {error}");
            return ExitCode::from(2);
        }
    };

    for raw_line in script.lines() {
        let line = raw_line.trim_end();
        if line.trim().is_empty() || line.trim_start().starts_with('#') {
            continue;
        }
        let words: Vec<&str> = line.split_whitespace().collect();
        let command = words[0];

        match command {
            "add" | "addtl" => {
                if words.len() != 3 {
                    return fail("bad add", line);
                }
                let event_type: i32 = match words[1].parse() {
                    Ok(value) => value,
                    Err(_) => return fail("bad type", line),
                };
                let payload = match from_hex(words[2]) {
                    Some(payload) => payload,
                    None => return fail("bad hex", line),
                };
                let event = if command == "add" {
                    if payload.len() % 4 != 0 {
                        println!("skip add type={event_type} len={} reason=unaligned", payload.len());
                        continue;
                    }
                    let id = writer.next_event_id();
                    println!("add type={event_type} id={id} datalen={}", payload.len());
                    make_event(id, event_type, 0, &payload)
                } else {
                    let data = store_tl_string(&payload);
                    let id = writer.next_event_id();
                    println!(
                        "addtl type={event_type} id={id} datalen={} payload={}",
                        data.len(),
                        payload.len()
                    );
                    make_event(id, event_type, 0, &data)
                };
                if let Err(error) = writer.add_frame(event) {
                    eprintln!("binlog_write_probe: {error}");
                    return ExitCode::from(2);
                }
            }
            // `count` identical raw adds narrated once: ids are still assigned
            // one by one, so first/nextid pin the counter without a line each.
            "bulk" => {
                if words.len() != 4 {
                    return fail("bad bulk", line);
                }
                let count: u64 = match words[1].parse() {
                    Ok(value) => value,
                    Err(_) => return fail("bad count", line),
                };
                let event_type: i32 = match words[2].parse() {
                    Ok(value) => value,
                    Err(_) => return fail("bad type", line),
                };
                let payload = match from_hex(words[3]) {
                    Some(payload) => payload,
                    None => return fail("bad hex", line),
                };
                if payload.len() % 4 != 0 {
                    println!("skip bulk type={event_type} len={} reason=unaligned", payload.len());
                    continue;
                }
                let first = writer.last_event_id + 1;
                for _ in 0..count {
                    let id = writer.next_event_id();
                    let event = make_event(id, event_type, 0, &payload);
                    if let Err(error) = writer.add_frame(event) {
                        eprintln!("binlog_write_probe: {error}");
                        return ExitCode::from(2);
                    }
                }
                println!(
                    "bulk n={count} first={first} datalen={} nextid={}",
                    payload.len(),
                    writer.last_event_id + 1
                );
            }
            "rewrite" => {
                if words.len() != 4 {
                    return fail("bad rewrite", line);
                }
                let target: u64 = match words[1].parse() {
                    Ok(value) => value,
                    Err(_) => return fail("bad target", line),
                };
                let event_type: i32 = match words[2].parse() {
                    Ok(value) => value,
                    Err(_) => return fail("bad type", line),
                };
                let payload = match from_hex(words[3]) {
                    Some(payload) => payload,
                    None => return fail("bad hex", line),
                };
                if payload.len() % 4 != 0 {
                    println!(
                        "skip rewrite target={target} type={event_type} len={} reason=unaligned",
                        payload.len()
                    );
                    continue;
                }
                let seq = writer.next_event_id();
                println!(
                    "rewrite seq={seq} target={target} type={event_type} datalen={}",
                    payload.len()
                );
                let event = make_event(target, event_type, FLAG_REWRITE, &payload);
                if let Err(error) = writer.add_frame(event) {
                    eprintln!("binlog_write_probe: {error}");
                    return ExitCode::from(2);
                }
            }
            "erase" => {
                if words.len() != 2 {
                    return fail("bad erase", line);
                }
                let target: u64 = match words[1].parse() {
                    Ok(value) => value,
                    Err(_) => return fail("bad target", line),
                };
                let seq = writer.next_event_id();
                println!("erase seq={seq} target={target}");
                let event = make_event(target, SERVICE_EMPTY, FLAG_REWRITE, &[]);
                if let Err(error) = writer.add_frame(event) {
                    eprintln!("binlog_write_probe: {error}");
                    return ExitCode::from(2);
                }
            }
            "erasebatch" => {
                if words.len() != 2 {
                    return fail("bad erasebatch", line);
                }
                let targets: Vec<u64> = match words[1]
                    .split(',')
                    .map(|item| item.parse::<u64>())
                    .collect::<Result<_, _>>()
                {
                    Ok(targets) => targets,
                    Err(_) => return fail("bad target list", line),
                };
                let seq = writer.last_event_id + 1;
                for &target in &targets {
                    writer.next_event_id();
                    let event = make_event(target, SERVICE_EMPTY, FLAG_REWRITE, &[]);
                    if let Err(error) = writer.add_frame(event) {
                        eprintln!("binlog_write_probe: {error}");
                        return ExitCode::from(2);
                    }
                }
                println!("erasebatch seq={seq} targets={}", targets.len());
            }
            "change_key" => {
                if words.len() < 2 {
                    return fail("bad change_key", line);
                }
                let key = match words[1] {
                    "empty" => None,
                    "raw" => {
                        if words.len() != 3 {
                            return fail("bad change_key", line);
                        }
                        match from_hex(words[2]) {
                            Some(key) => Some(key),
                            None => return fail("bad change_key hex", line),
                        }
                    }
                    _ => return fail("bad change_key mode", line),
                };
                // `Binlog::change_key` -> do_reindex: a fresh header (new salt and
                // iv) and the live frames re-encrypted under the new key.
                if let Err(error) = writer.change_key(key) {
                    eprintln!("binlog_write_probe: {error}");
                    return ExitCode::from(2);
                }
                println!("change_key {}", words[1]);
            }
            "lazy" => {
                if let Err(error) = writer.lazy_flush() {
                    eprintln!("binlog_write_probe: {error}");
                    return ExitCode::from(2);
                }
                println!("lazy");
            }
            "flush" => {
                if let Err(error) = writer.flush() {
                    eprintln!("binlog_write_probe: {error}");
                    return ExitCode::from(2);
                }
                println!("flush");
            }
            "sync" => {
                if let Err(error) = writer.sync() {
                    eprintln!("binlog_write_probe: {error}");
                    return ExitCode::from(2);
                }
                println!("sync");
            }
            "close" => {
                let ok = writer.close().is_ok();
                println!("close ok={}", i32::from(ok));
            }
            "reopen" => {
                let ok = writer.reopen().is_ok();
                println!("reopen ok={}", i32::from(ok));
            }
            "nextid" => {
                let id = writer.next_event_id();
                println!("nextid {id}");
            }
            _ => return fail("unknown command", line),
        }
    }

    if let Err(error) = print_summary(out_path) {
        eprintln!("binlog_write_probe: {error}");
        return ExitCode::from(2);
    }
    ExitCode::SUCCESS
}