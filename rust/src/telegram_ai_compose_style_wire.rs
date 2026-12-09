//! The `AiComposeStyle` TL wire (`td/telegram/AiComposeStyle.hpp:16-72`): the
//! `store`/`parse` template pair.
//!
//! A `uint32` flag word with six bits in `STORE_FLAG` order: the derived
//! `!tone_name_.empty()`, `tone_id_ != 0`, `tone_access_hash_ != 0` and
//! `!to_language_code_.empty()`, then the two real bits `emojify_` and
//! `proofread_`. Then `tone_type_` as a raw `int32` (the private enum is not
//! validated), the optional TL string tone name, the optional int64 tone id and
//! access hash, and the optional TL string language code.
//!
//! The default object is 8 bytes. `store` recomputes the four derived bits, so
//! a set bit with an empty string or a zero integer re-stores without its
//! payload while the parse still succeeds. Nothing CHECKs and there is no
//! version branch. `is_empty()` is `tone_type == None && language empty &&
//! neither boolean`; the tone name, id and access hash do not enter it.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `AiComposeStyle::ToneType` (`AiComposeStyle.h:17`); the wire stores the raw
/// int32, so an out-of-range value survives a round-trip.
pub const TONE_NONE: i32 = 0;

/// `td::AiComposeStyle` (`AiComposeStyle.h:16-24`).
#[derive(Clone, Default, PartialEq, Eq, Debug)]
pub struct AiComposeStyleWire {
    pub tone_type: i32,
    pub tone_name: Vec<u8>,
    pub tone_id: i64,
    pub tone_access_hash: i64,
    pub to_language_code: Vec<u8>,
    pub emojify: bool,
    pub proofread: bool,
}

impl AiComposeStyleWire {
    /// `AiComposeStyle::is_empty` (`AiComposeStyle.h:33-35`).
    pub fn is_empty(&self) -> bool {
        self.tone_type == TONE_NONE
            && self.to_language_code.is_empty()
            && !self.emojify
            && !self.proofread
    }

    /// `AiComposeStyle::store` (`AiComposeStyle.hpp:16-43`): the six flag
    /// bits, the raw tone type, then the four optional payloads in order.
    pub fn store(&self, writer: &mut TlWriter) {
        let has_tone_name = !self.tone_name.is_empty();
        let has_tone_id = self.tone_id != 0;
        let has_tone_access_hash = self.tone_access_hash != 0;
        let has_to_language_code = !self.to_language_code.is_empty();
        let mut flags = 0u32;
        if has_tone_name {
            flags |= 1;
        }
        if has_tone_id {
            flags |= 2;
        }
        if has_tone_access_hash {
            flags |= 4;
        }
        if has_to_language_code {
            flags |= 8;
        }
        if self.emojify {
            flags |= 0x10;
        }
        if self.proofread {
            flags |= 0x20;
        }
        writer.store_uint(flags);
        writer.store_int(self.tone_type);
        if has_tone_name {
            writer.store_string(&self.tone_name);
        }
        if has_tone_id {
            writer.store_long(self.tone_id);
        }
        if has_tone_access_hash {
            writer.store_long(self.tone_access_hash);
        }
        if has_to_language_code {
            writer.store_string(&self.to_language_code);
        }
    }

    /// `AiComposeStyle::parse` (`AiComposeStyle.hpp:45-72`): the flag word
    /// (bits above the sixth record an error and parsing continues), the raw
    /// tone type, then the four optional payloads. Nothing validates.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        if flags & !0x3f != 0 {
            reader.set_error();
        }
        let tone_type = reader.fetch_int();
        let tone_name = if flags & 1 != 0 { reader.fetch_string() } else { Vec::new() };
        let tone_id = if flags & 2 != 0 { reader.fetch_long() } else { 0 };
        let tone_access_hash = if flags & 4 != 0 { reader.fetch_long() } else { 0 };
        let to_language_code = if flags & 8 != 0 { reader.fetch_string() } else { Vec::new() };
        AiComposeStyleWire {
            tone_type,
            tone_name,
            tone_id,
            tone_access_hash,
            to_language_code,
            emojify: flags & 0x10 != 0,
            proofread: flags & 0x20 != 0,
        }
    }
}