//! `td/telegram/MessageOrigin.hpp:16-67`: the `store`/`parse` templates.
//!
//! Wire: a `uint32` of five flags in `STORE_FLAG` order — sender user id,
//! sender dialog id, message id, author signature, sender name. Every bit is
//! computed from the data, and then the five fields follow in that order when
//! their bit is set: two `int64` ids, an `int64` message id, two strings.
//!
//! `parse` does not validate the ids, so a wire carrying an invalid one
//! re-stores without it and the flag word changes. The dialog id is CHECKed to
//! be a channel right after it is read, and a truncated read yields `0`, which
//! fails the same check. `UserId::parse` switches between `int64` and `int32`
//! on `parser.version()` (`Version::Support64BitIds` is 33).
//!
//! `DialogId::get_type()` (`td/telegram/DialogId.cpp:22-44`) has an ordering
//! quirk: `ZERO_SECRET_CHAT_ID` itself falls through to the monoforum channel
//! range, and `ZERO_CHANNEL_ID` itself is a secret chat.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};
use crate::telegram_dialog_id::{DialogId, DialogType, MAX_USER_ID};
use crate::telegram_message_id::MessageId;

/// `td/telegram/Version.h:49` (`Support64BitIds`, the 33rd entry).
pub const SUPPORT_64_BIT_IDS: i32 = 33;

/// `Version::Next - 1`, the version `p` parses with.
pub const CURRENT_VERSION: i32 = 61;

#[derive(Clone, Default)]
pub struct MessageOrigin {
    pub sender_user_id: i64,
    pub sender_dialog_id: i64,
    pub message_id: i64,
    pub author_signature: Vec<u8>,
    pub sender_name: Vec<u8>,
}

/// `UserId::is_valid()` (`UserId.h:36-38`).
pub fn is_valid_user_id(id: i64) -> bool {
    0 < id && id <= MAX_USER_ID
}

/// `DialogId::get_type()` (`DialogId.cpp:22-44`), reusing the shared port.
pub fn dialog_type(id: i64) -> DialogType {
    DialogId::from_int64(id).get_type()
}

/// `MessageId::is_valid()` (`MessageId.cpp:115-124`), reusing the shared port.
pub fn is_valid_message_id(id: i64) -> bool {
    MessageId::from_int64(id).is_valid()
}

impl MessageOrigin {
    pub fn store(&self, writer: &mut TlWriter) {
        let has_sender_user_id = is_valid_user_id(self.sender_user_id);
        let has_sender_dialog_id = dialog_type(self.sender_dialog_id) != DialogType::None;
        let has_message_id = is_valid_message_id(self.message_id);
        let has_author_signature = !self.author_signature.is_empty();
        let has_sender_name = !self.sender_name.is_empty();
        let mut flags = 0u32;
        for (index, flag) in [has_sender_user_id, has_sender_dialog_id, has_message_id, has_author_signature, has_sender_name]
            .iter()
            .enumerate()
        {
            if *flag {
                flags |= 1 << index;
            }
        }
        writer.store_uint(flags);
        if has_sender_user_id {
            writer.store_long(self.sender_user_id);
        }
        if has_sender_dialog_id {
            writer.store_long(self.sender_dialog_id);
        }
        if has_message_id {
            writer.store_long(self.message_id);
        }
        if has_author_signature {
            writer.store_string(&self.author_signature);
        }
        if has_sender_name {
            writer.store_string(&self.sender_name);
        }
    }

    pub fn parse(reader: &mut TlReader) -> MessageOrigin {
        Self::parse_with_version(reader, CURRENT_VERSION)
    }

    pub fn parse_with_version(reader: &mut TlReader, version: i32) -> MessageOrigin {
        let flags = reader.fetch_uint();
        let has_sender_user_id = flags & 1 != 0;
        let has_sender_dialog_id = flags & 2 != 0;
        let has_message_id = flags & 4 != 0;
        let has_author_signature = flags & 8 != 0;
        let has_sender_name = flags & 16 != 0;
        if flags & !0x1f != 0 {
            reader.set_error();
        }
        let mut origin = MessageOrigin::default();
        if has_sender_user_id {
            origin.sender_user_id = if version < SUPPORT_64_BIT_IDS {
                reader.fetch_int() as i64
            } else {
                reader.fetch_long()
            };
        }
        if has_sender_dialog_id {
            origin.sender_dialog_id = reader.fetch_long();
            assert!(
                dialog_type(origin.sender_dialog_id) == DialogType::Channel,
                "MessageOrigin::parse CHECK(sender_dialog_id type == Channel)"
            );
        }
        if has_message_id {
            origin.message_id = reader.fetch_long();
        }
        if has_author_signature {
            origin.author_signature = reader.fetch_string();
        }
        if has_sender_name {
            origin.sender_name = reader.fetch_string();
        }
        origin
    }
}