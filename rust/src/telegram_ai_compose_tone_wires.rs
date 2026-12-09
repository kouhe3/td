//! The `AiComposeToneExample` / `AiComposeTone` / `AiComposeTones` TL wires
//! (`td/telegram/AiComposeToneExample.hpp:16-27`, `td/telegram/AiComposeTone.hpp:16-117`).
//!
//! `AiComposeToneExample`: a zero-bit `uint32` flag word (the macros still write
//! it; any set bit records an error at 4), then two `FormattedText` values. The
//! `FormattedText` pair lives in `telegram_message_entity_wire`: the TL string,
//! the `vector<MessageEntity>` count and the elements, with
//! `remove_empty_entities` on parse only. `is_empty()` is the AND of the two
//! `FormattedText::is_empty()`, and that one is only `text.empty()` -- entities
//! on an empty text do not count.
//!
//! `AiComposeTone`: an eight-bit flag word -- bit0 `is_creator_` as-is, bit1
//! `custom_emoji_id_ != 0`, bit2 `id_ != 0`, bit3 `access_hash_ != 0`, bit4
//! `install_count_ != 0`, bit5 `author_user_id_ != UserId()`, bit6
//! `!prompt_.empty()`, bit7 `!english_example_.is_empty()` -- then the raw
//! `int32` of the private `Type` enum, the slug string, the optional int64
//! custom emoji id, the title string, and the optional int64 id, int64 access
//! hash, int32 install count, int64 author user id (`UserId::parse` switches at
//! `Version::Support64BitIds`), prompt string and example. The default object is
//! 16 bytes; `store` recomputes every derived bit, so a non-canonical parsed bit
//! is dropped on restore. Nothing validates.
//!
//! `AiComposeTones`: the zero-bit flag word, the `vector<AiComposeTone>` (an
//! int32 count written even when empty, the guard compares it with the
//! remaining byte count) and the trailing int64 `hash_`. The default container
//! is 16 bytes.

#![allow(dead_code)]

use crate::telegram_message_entity_wire::FormattedTextWire;
use crate::tl_binary::{TlReader, TlWriter};

/// `static_cast<int32>(td::Version::Support64BitIds)`, measured as 33.
pub const SUPPORT_64_BIT_IDS: i32 = 33;

fn fetch_user_id(reader: &mut TlReader, version: i32) -> i64 {
    if version >= SUPPORT_64_BIT_IDS {
        reader.fetch_long()
    } else {
        reader.fetch_int() as i64
    }
}

/// `td::AiComposeToneExample` (`AiComposeToneExample.h:20-38`).
#[derive(Clone, Default, PartialEq, Eq, Debug)]
pub struct AiComposeToneExampleWire {
    pub from_text: FormattedTextWire,
    pub to_text: FormattedTextWire,
}

impl AiComposeToneExampleWire {
    /// `AiComposeToneExample::is_empty`: only the two texts count.
    pub fn is_empty(&self) -> bool {
        self.from_text.text.is_empty() && self.to_text.text.is_empty()
    }

    /// `AiComposeToneExample::store` (`AiComposeToneExample.hpp:16-23`).
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_uint(0);
        self.from_text.store(writer);
        self.to_text.store(writer);
    }

    /// `AiComposeToneExample::parse` (`AiComposeToneExample.hpp:25-31`): the
    /// zero-bit flag word rejects any set bit at offset 4 and keeps going.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        if flags != 0 {
            reader.set_error();
        }
        let from_text = FormattedTextWire::parse(reader);
        let to_text = FormattedTextWire::parse(reader);
        Self { from_text, to_text }
    }
}

/// `td::AiComposeTone` (`AiComposeTone.h:25-78`).
#[derive(Clone, Default, PartialEq, Eq, Debug)]
pub struct AiComposeToneWire {
    pub type_: i32,
    pub slug: Vec<u8>,
    pub custom_emoji_id: i64,
    pub title: Vec<u8>,
    pub is_creator: bool,
    pub id: i64,
    pub access_hash: i64,
    pub install_count: i32,
    pub author_user_id: i64,
    pub prompt: Vec<u8>,
    pub english_example: AiComposeToneExampleWire,
}

impl AiComposeToneWire {
    /// `AiComposeTone::store` (`AiComposeTone.hpp:16-59`).
    pub fn store(&self, writer: &mut TlWriter) {
        let has_custom_emoji_id = self.custom_emoji_id != 0;
        let has_id = self.id != 0;
        let has_access_hash = self.access_hash != 0;
        let has_install_count = self.install_count != 0;
        let has_author_user_id = self.author_user_id != 0;
        let has_prompt = !self.prompt.is_empty();
        let has_english_example = !self.english_example.is_empty();
        let flags = u32::from(self.is_creator)
            | (u32::from(has_custom_emoji_id) << 1)
            | (u32::from(has_id) << 2)
            | (u32::from(has_access_hash) << 3)
            | (u32::from(has_install_count) << 4)
            | (u32::from(has_author_user_id) << 5)
            | (u32::from(has_prompt) << 6)
            | (u32::from(has_english_example) << 7);
        writer.store_uint(flags);
        writer.store_int(self.type_);
        writer.store_string(&self.slug);
        if has_custom_emoji_id {
            writer.store_long(self.custom_emoji_id);
        }
        writer.store_string(&self.title);
        if has_id {
            writer.store_long(self.id);
        }
        if has_access_hash {
            writer.store_long(self.access_hash);
        }
        if has_install_count {
            writer.store_int(self.install_count);
        }
        if has_author_user_id {
            writer.store_long(self.author_user_id);
        }
        if has_prompt {
            writer.store_string(&self.prompt);
        }
        if has_english_example {
            self.english_example.store(writer);
        }
    }

    /// `AiComposeTone::parse` (`AiComposeTone.hpp:61-100`): the flag word
    /// rejects bits above bit 7 at offset 4 and keeps going; `UserId` takes the
    /// version branch.
    pub fn parse(reader: &mut TlReader, version: i32) -> Self {
        let flags = reader.fetch_uint();
        if flags & !0xFF != 0 {
            reader.set_error();
        }
        let type_ = reader.fetch_int();
        let slug = reader.fetch_string();
        let custom_emoji_id = if flags & (1 << 1) != 0 { reader.fetch_long() } else { 0 };
        let title = reader.fetch_string();
        let id = if flags & (1 << 2) != 0 { reader.fetch_long() } else { 0 };
        let access_hash = if flags & (1 << 3) != 0 { reader.fetch_long() } else { 0 };
        let install_count = if flags & (1 << 4) != 0 { reader.fetch_int() } else { 0 };
        let author_user_id = if flags & (1 << 5) != 0 { fetch_user_id(reader, version) } else { 0 };
        let prompt = if flags & (1 << 6) != 0 { reader.fetch_string() } else { Vec::new() };
        let english_example =
            if flags & (1 << 7) != 0 { AiComposeToneExampleWire::parse(reader) } else { Default::default() };
        Self {
            type_,
            slug,
            custom_emoji_id,
            title,
            is_creator: flags & 1 != 0,
            id,
            access_hash,
            install_count,
            author_user_id,
            prompt,
            english_example,
        }
    }
}

/// `td::AiComposeTones` (`AiComposeTone.h:80-98`).
#[derive(Clone, Default, PartialEq, Eq, Debug)]
pub struct AiComposeTonesWire {
    pub tones: Vec<AiComposeToneWire>,
    pub hash: i64,
}

impl AiComposeTonesWire {
    /// `AiComposeTones::store` (`AiComposeTone.hpp:102-110`).
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_uint(0);
        writer.store_vector_len(self.tones.len());
        for tone in &self.tones {
            tone.store(writer);
        }
        writer.store_long(self.hash);
    }

    /// `AiComposeTones::parse` (`AiComposeTone.hpp:112-117`): the count guard
    /// leaves the vector empty, then the trailing hash still reads.
    pub fn parse(reader: &mut TlReader, version: i32) -> Self {
        let flags = reader.fetch_uint();
        if flags != 0 {
            reader.set_error();
        }
        let tones = match reader.fetch_vector_len() {
            Some(size) => {
                let mut tones = Vec::with_capacity(size);
                for _ in 0..size {
                    tones.push(AiComposeToneWire::parse(reader, version));
                }
                tones
            }
            None => Vec::new(),
        };
        let hash = reader.fetch_long();
        Self { tones, hash }
    }
}
