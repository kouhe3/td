//! `td/telegram/EmojiGroup.hpp:14-63`: the `store`/`parse` templates of
//! `EmojiGroup` and `EmojiGroupList`.
//!
//! Wire:
//!   `EmojiGroupList`: `used_language_codes_` (string), `hash_` (`int32`) and
//!   `vector<EmojiGroup>` (`int32` count + each group); `next_reload_time_` never
//!   reaches the wire.
//!   `EmojiGroup`: a `uint32` of three flags — bit 0 `is_greeting_`, bit 1
//!   `is_premium_` (copied), bit 2 `has_emojis` (`!emojis_.empty()`) — then the
//!   title string, the `CustomEmojiId` icon (a bare `int64`) and the optional
//!   `vector<string>` of emojis.
//!
//! `parse` has a **version split**: below `Version::SupportMoreEmojiGroups`
//! (53) it reads no flag word at all and assumes `has_emojis = true`, while
//! `store` always writes the flags. No CHECK.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td/telegram/EmojiGroup.hpp:42` — `Version::SupportMoreEmojiGroups`.
pub const SUPPORT_MORE_EMOJI_GROUPS: i32 = 53;

/// `td/telegram/EmojiGroup.h:19-42`.
#[derive(Clone, Default)]
pub struct EmojiGroup {
    pub title: Vec<u8>,
    pub icon_custom_emoji_id: i64,
    pub emojis: Vec<Vec<u8>>,
    pub is_greeting: bool,
    pub is_premium: bool,
}

impl EmojiGroup {
    pub fn store(&self, writer: &mut TlWriter) {
        let has_emojis = !self.emojis.is_empty();
        let flags = u32::from(self.is_greeting) | (u32::from(self.is_premium) << 1) | (u32::from(has_emojis) << 2);
        writer.store_uint(flags);
        writer.store_string(&self.title);
        writer.store_long(self.icon_custom_emoji_id);
        if has_emojis {
            writer.store_vector_len(self.emojis.len());
            for emoji in &self.emojis {
                writer.store_string(emoji);
            }
        }
    }

    pub fn parse(reader: &mut TlReader, version: i32) -> EmojiGroup {
        let mut group = EmojiGroup::default();
        let has_emojis = if version >= SUPPORT_MORE_EMOJI_GROUPS {
            let flags = reader.fetch_uint();
            if flags & !0x7 != 0 {
                reader.set_error();
            }
            group.is_greeting = flags & 1 != 0;
            group.is_premium = flags & 2 != 0;
            flags & 4 != 0
        } else {
            true
        };
        group.title = reader.fetch_string();
        group.icon_custom_emoji_id = reader.fetch_long();
        if has_emojis {
            if let Some(size) = reader.fetch_vector_len() {
                group.emojis.reserve(size);
                for _ in 0..size {
                    group.emojis.push(reader.fetch_string());
                }
            }
        }
        group
    }
}

/// `td/telegram/EmojiGroup.h:44-77`.
#[derive(Clone, Default)]
pub struct EmojiGroupList {
    pub used_language_codes: Vec<u8>,
    pub hash: i32,
    pub emoji_groups: Vec<EmojiGroup>,
}

impl EmojiGroupList {
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_string(&self.used_language_codes);
        writer.store_int(self.hash);
        writer.store_vector_len(self.emoji_groups.len());
        for group in &self.emoji_groups {
            group.store(writer);
        }
    }

    pub fn parse(reader: &mut TlReader, version: i32) -> EmojiGroupList {
        let mut list = EmojiGroupList { used_language_codes: reader.fetch_string(), hash: reader.fetch_int(), ..Default::default() };
        if let Some(size) = reader.fetch_vector_len() {
            list.emoji_groups.reserve(size);
            for _ in 0..size {
                list.emoji_groups.push(EmojiGroup::parse(reader, version));
            }
        }
        list
    }
}