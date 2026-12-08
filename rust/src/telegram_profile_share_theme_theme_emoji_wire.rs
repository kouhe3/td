//! The `ProfileShareTheme::ThemeEmoji` TL wire
//! (`td/telegram/ProfileShareTheme.hpp:17-47`): the `store`/`parse` pair of the
//! nested struct (`ProfileShareTheme.h:27-39`).
//!
//! A `uint32` flag word with two derived bits, in this order: bit0
//! `!emoji.is_empty()`, bit1 `custom_emoji_id.is_valid()` (the int64 is not
//! zero). Then the optional `emoji` (TL string) and the optional
//! `custom_emoji_id` (int64). Nothing is validated: a hand-written wire can set
//! bit1 with id 0 (the restore then drops the bit) and a negative id stays
//! valid. No `CHECK`, no versioned field, no parse-time reset.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td::ProfileShareTheme::ThemeEmoji` (`ProfileShareTheme.h:27-39`).
#[derive(Clone, Default, PartialEq, Eq, Debug)]
pub struct ThemeEmojiWire {
    pub emoji: Vec<u8>,
    pub custom_emoji_id: i64,
}

impl ThemeEmojiWire {
    fn flags(&self) -> u32 {
        ((!self.emoji.is_empty()) as u32) | ((self.custom_emoji_id != 0) as u32) << 1
    }

    /// `ThemeEmoji::store` (`ProfileShareTheme.hpp:17-32`).
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_uint(self.flags());
        if !self.emoji.is_empty() {
            writer.store_string(&self.emoji);
        }
        if self.custom_emoji_id != 0 {
            writer.store_long(self.custom_emoji_id);
        }
    }

    /// `ThemeEmoji::parse` (`ProfileShareTheme.hpp:34-47`): the flag word (bits
    /// above the second record an error and parsing continues on zeros), then
    /// each field by its bit.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        if flags & !0x3 != 0 {
            reader.set_error();
        }
        let emoji = if flags & 1 != 0 { reader.fetch_string() } else { Vec::new() };
        let custom_emoji_id = if flags & 2 != 0 { reader.fetch_long() } else { 0 };
        ThemeEmojiWire { emoji, custom_emoji_id }
    }
}