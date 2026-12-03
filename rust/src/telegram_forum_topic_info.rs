//! `td/telegram/ForumTopicInfo.hpp:15-53` and its nested
//! `td/telegram/ForumTopicIcon.hpp:14-41`: the `store`/`parse` templates.
//!
//! `ForumTopicInfo` wire: a `uint32` of four **copied** flags (is_outgoing,
//! is_closed, is_hidden, is_title_missing — nothing is computed), then the
//! dialog id (`int64`), the forum topic id (`int32`), the title (string), the
//! icon, the creation date (`int32`) and the creator dialog id (`int64`).
//!
//! `ForumTopicIcon` wire: a `uint32` of one flag (has_custom_emoji_id =
//! `CustomEmojiId::is_valid()` = `!= 0`), the color (`int32`) and the optional
//! custom emoji id (`int64`). The object's default color is `0x6FB9F0`, but
//! `parse` always overwrites it, so that default is only visible through
//! `store`.
//!
//! Neither pair validates anything; there is no CHECK.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td/telegram/ForumTopicIcon.h:18`.
pub const DEFAULT_ICON_COLOR: i32 = 0x6F_B9_F0;

#[derive(Clone)]
pub struct ForumTopicIcon {
    pub color: i32,
    pub custom_emoji_id: i64,
}

impl Default for ForumTopicIcon {
    fn default() -> Self {
        ForumTopicIcon { color: DEFAULT_ICON_COLOR, custom_emoji_id: 0 }
    }
}

impl ForumTopicIcon {
    pub fn store(&self, writer: &mut TlWriter) {
        let has_custom_emoji_id = self.custom_emoji_id != 0;
        writer.store_uint(if has_custom_emoji_id { 1 } else { 0 });
        writer.store_int(self.color);
        if has_custom_emoji_id {
            writer.store_long(self.custom_emoji_id);
        }
    }

    pub fn parse(reader: &mut TlReader) -> ForumTopicIcon {
        let flags = reader.fetch_uint();
        let has_custom_emoji_id = flags & 1 != 0;
        if flags & !0x1 != 0 {
            reader.set_error();
        }
        let mut icon = ForumTopicIcon::default();
        icon.color = reader.fetch_int();
        if has_custom_emoji_id {
            icon.custom_emoji_id = reader.fetch_long();
        }
        icon
    }
}

#[derive(Clone, Default)]
pub struct ForumTopicInfo {
    pub dialog_id: i64,
    pub forum_topic_id: i32,
    pub title: Vec<u8>,
    pub icon: ForumTopicIcon,
    pub creation_date: i32,
    pub creator_dialog_id: i64,
    pub is_outgoing: bool,
    pub is_closed: bool,
    pub is_hidden: bool,
    pub is_title_missing: bool,
}

impl ForumTopicInfo {
    pub fn store(&self, writer: &mut TlWriter) {
        let mut flags = 0u32;
        for (index, flag) in [self.is_outgoing, self.is_closed, self.is_hidden, self.is_title_missing]
            .iter()
            .enumerate()
        {
            if *flag {
                flags |= 1 << index;
            }
        }
        writer.store_uint(flags);
        writer.store_long(self.dialog_id);
        writer.store_int(self.forum_topic_id);
        writer.store_string(&self.title);
        self.icon.store(writer);
        writer.store_int(self.creation_date);
        writer.store_long(self.creator_dialog_id);
    }

    pub fn parse(reader: &mut TlReader) -> ForumTopicInfo {
        let flags = reader.fetch_uint();
        if flags & !0xf != 0 {
            reader.set_error();
        }
        let mut info = ForumTopicInfo {
            is_outgoing: flags & 1 != 0,
            is_closed: flags & 2 != 0,
            is_hidden: flags & 4 != 0,
            is_title_missing: flags & 8 != 0,
            ..Default::default()
        };
        info.dialog_id = reader.fetch_long();
        info.forum_topic_id = reader.fetch_int();
        info.title = reader.fetch_string();
        info.icon = ForumTopicIcon::parse(reader);
        info.creation_date = reader.fetch_int();
        info.creator_dialog_id = reader.fetch_long();
        info
    }
}