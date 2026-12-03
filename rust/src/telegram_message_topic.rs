//! `td/telegram/MessageTopic.hpp:16-78`: the `store`/`parse` templates.
//!
//! Wire: a `uint32` of five flags in `STORE_FLAG` order — has_type,
//! has_dialog_id, has_top_thread_message_id, has_forum_topic_id,
//! has_saved_messages_topic_id. Every bit is computed from the data
//! (`type_ != None`, `DialogId::is_valid`, `MessageId::is_valid`,
//! `ForumTopicId::is_valid()` = `id > 0`), then the fields follow in the same
//! order: the `Type` (`int32`), the dialog id (`int64`), the top thread message
//! id (`int64`), the forum topic id (`int32`), the saved messages topic id
//! (`int64`, a `DialogId`).
//!
//! The enum overloads in `tl_helpers.h:240-248` cast to/from `int32` and
//! validate nothing, so a parsed `Type` of `7` or `-1` stays and keeps its bit.
//! There is no CHECK anywhere here: an invalid id that `parse` read is simply
//! not re-stored.

#![allow(dead_code)]

use crate::telegram_dialog_id::DialogId;
use crate::telegram_message_id::MessageId;
use crate::tl_binary::{TlReader, TlWriter};

/// `td/telegram/MessageTopic.h:26`: `None`, `Thread`, `Forum`, `Monoforum`,
/// `SavedMessages`.
pub const TYPE_NONE: i32 = 0;
pub const TYPE_THREAD: i32 = 1;
pub const TYPE_FORUM: i32 = 2;
pub const TYPE_MONOFORUM: i32 = 3;
pub const TYPE_SAVED_MESSAGES: i32 = 4;

#[derive(Clone, Default)]
pub struct MessageTopic {
    pub type_: i32,
    pub dialog_id: i64,
    pub top_thread_message_id: i64,
    pub forum_topic_id: i32,
    pub saved_messages_topic_id: i64,
}

/// `ForumTopicId::is_valid()` (`td/telegram/ForumTopicId.h:61-63`).
pub fn is_valid_forum_topic_id(id: i32) -> bool {
    id > 0
}

/// `DialogId::is_valid()`.
pub fn is_valid_dialog_id(id: i64) -> bool {
    DialogId::from_int64(id).is_valid()
}

/// `MessageId::is_valid()`.
pub fn is_valid_message_id(id: i64) -> bool {
    MessageId::from_int64(id).is_valid()
}

impl MessageTopic {
    pub fn store(&self, writer: &mut TlWriter) {
        let has_type = self.type_ != TYPE_NONE;
        let has_dialog_id = is_valid_dialog_id(self.dialog_id);
        let has_top_thread_message_id = is_valid_message_id(self.top_thread_message_id);
        let has_forum_topic_id = is_valid_forum_topic_id(self.forum_topic_id);
        let has_saved_messages_topic_id = is_valid_dialog_id(self.saved_messages_topic_id);
        let mut flags = 0u32;
        for (index, flag) in [
            has_type,
            has_dialog_id,
            has_top_thread_message_id,
            has_forum_topic_id,
            has_saved_messages_topic_id,
        ]
        .iter()
        .enumerate()
        {
            if *flag {
                flags |= 1 << index;
            }
        }
        writer.store_uint(flags);
        if has_type {
            writer.store_int(self.type_);
        }
        if has_dialog_id {
            writer.store_long(self.dialog_id);
        }
        if has_top_thread_message_id {
            writer.store_long(self.top_thread_message_id);
        }
        if has_forum_topic_id {
            writer.store_int(self.forum_topic_id);
        }
        if has_saved_messages_topic_id {
            writer.store_long(self.saved_messages_topic_id);
        }
    }

    pub fn parse(reader: &mut TlReader) -> MessageTopic {
        let flags = reader.fetch_uint();
        let has_type = flags & 1 != 0;
        let has_dialog_id = flags & 2 != 0;
        let has_top_thread_message_id = flags & 4 != 0;
        let has_forum_topic_id = flags & 8 != 0;
        let has_saved_messages_topic_id = flags & 16 != 0;
        if flags & !0x1f != 0 {
            reader.set_error();
        }
        let mut topic = MessageTopic::default();
        if has_type {
            topic.type_ = reader.fetch_int();
        }
        if has_dialog_id {
            topic.dialog_id = reader.fetch_long();
        }
        if has_top_thread_message_id {
            topic.top_thread_message_id = reader.fetch_long();
        }
        if has_forum_topic_id {
            topic.forum_topic_id = reader.fetch_int();
        }
        if has_saved_messages_topic_id {
            topic.saved_messages_topic_id = reader.fetch_long();
        }
        topic
    }
}