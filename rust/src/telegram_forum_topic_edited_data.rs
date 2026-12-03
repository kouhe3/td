//! `td/telegram/ForumTopicEditedData.hpp:14-59`: the `store`/`parse` templates.
//!
//! Wire: a `uint32` of six flags in `STORE_FLAG` order —
//! edit_icon_custom_emoji_id, edit_is_closed, is_closed, has_title
//! (`!title_.empty()`), has_icon_custom_emoji_id (`CustomEmojiId::is_valid()` =
//! `!= 0`), is_hidden. Then the optional title (string) and the optional custom
//! emoji id (`int64`).
//!
//! `edit_is_hidden_` has no `STORE_FLAG` and is not read by `parse`, so it never
//! reaches the wire; nothing in this pair prints it, which makes that loss
//! unobservable here.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

#[derive(Clone, Default)]
pub struct ForumTopicEditedData {
    pub title: Vec<u8>,
    pub icon_custom_emoji_id: i64,
    pub edit_icon_custom_emoji_id: bool,
    pub edit_is_closed: bool,
    pub is_closed: bool,
    pub edit_is_hidden: bool,
    pub is_hidden: bool,
}

impl ForumTopicEditedData {
    pub fn store(&self, writer: &mut TlWriter) {
        let has_title = !self.title.is_empty();
        let has_icon_custom_emoji_id = self.icon_custom_emoji_id != 0;
        let mut flags = 0u32;
        for (index, flag) in [
            self.edit_icon_custom_emoji_id,
            self.edit_is_closed,
            self.is_closed,
            has_title,
            has_icon_custom_emoji_id,
            self.is_hidden,
        ]
        .iter()
        .enumerate()
        {
            if *flag {
                flags |= 1 << index;
            }
        }
        writer.store_uint(flags);
        if has_title {
            writer.store_string(&self.title);
        }
        if has_icon_custom_emoji_id {
            writer.store_long(self.icon_custom_emoji_id);
        }
    }

    pub fn parse(reader: &mut TlReader) -> ForumTopicEditedData {
        let flags = reader.fetch_uint();
        let has_title = flags & 8 != 0;
        let has_icon_custom_emoji_id = flags & 16 != 0;
        if flags & !0x3f != 0 {
            reader.set_error();
        }
        let mut data = ForumTopicEditedData {
            edit_icon_custom_emoji_id: flags & 1 != 0,
            edit_is_closed: flags & 2 != 0,
            is_closed: flags & 4 != 0,
            is_hidden: flags & 32 != 0,
            ..Default::default()
        };
        if has_title {
            data.title = reader.fetch_string();
        }
        if has_icon_custom_emoji_id {
            data.icon_custom_emoji_id = reader.fetch_long();
        }
        data
    }
}