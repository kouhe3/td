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

/// `td/telegram/UserId.h:23`.
pub const MAX_USER_ID: i64 = (1 << 40) - 1;

/// `td/telegram/ChatId.h:23`.
pub const MAX_CHAT_ID: i64 = 999_999_999_999;

/// `td/telegram/ChannelId.h:24-26`.
pub const MAX_CHANNEL_ID: i64 = 1_000_000_000_000 - (1 << 31);
pub const MIN_MONOFORUM_CHANNEL_ID: i64 = 1_000_000_000_000 + (1 << 31) + 1;
pub const MAX_MONOFORUM_CHANNEL_ID: i64 = 3_000_000_000_000;

/// `td/telegram/DialogId.h:23-24`.
pub const ZERO_CHANNEL_ID: i64 = -1_000_000_000_000;
pub const ZERO_SECRET_CHAT_ID: i64 = -2_000_000_000_000;

/// `td/telegram/DialogId.h:19`: `None`, `User`, `Chat`, `Channel`, `SecretChat`.
pub const DIALOG_TYPE_NONE: i32 = 0;
pub const DIALOG_TYPE_USER: i32 = 1;
pub const DIALOG_TYPE_CHAT: i32 = 2;
pub const DIALOG_TYPE_CHANNEL: i32 = 3;
pub const DIALOG_TYPE_SECRET_CHAT: i32 = 4;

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

/// `DialogId::get_type()` (`DialogId.cpp:22-44`), branch order included.
pub fn dialog_type(id: i64) -> i32 {
    if id < 0 {
        if -MAX_CHAT_ID <= id {
            return DIALOG_TYPE_CHAT;
        }
        if ZERO_CHANNEL_ID - MAX_CHANNEL_ID <= id && id != ZERO_CHANNEL_ID {
            return DIALOG_TYPE_CHANNEL;
        }
        if ZERO_SECRET_CHAT_ID + i32::MIN as i64 <= id && id != ZERO_SECRET_CHAT_ID {
            return DIALOG_TYPE_SECRET_CHAT;
        }
        if ZERO_CHANNEL_ID - MAX_MONOFORUM_CHANNEL_ID <= id {
            return DIALOG_TYPE_CHANNEL;
        }
    } else if 0 < id && id <= MAX_USER_ID {
        return DIALOG_TYPE_USER;
    }
    DIALOG_TYPE_NONE
}

/// `MessageId::is_valid()` (`MessageId.cpp:115-124`).
pub fn is_valid_message_id(id: i64) -> bool {
    let max = (i32::MAX as i64) << 20;
    if id <= 0 || id > max {
        return false;
    }
    if (id & 0xFFFFF) == 0 {
        return true;
    }
    let message_type = id & 7;
    message_type == 1 || message_type == 2
}

impl MessageOrigin {
    pub fn store(&self, writer: &mut TlWriter) {
        let has_sender_user_id = is_valid_user_id(self.sender_user_id);
        let has_sender_dialog_id = dialog_type(self.sender_dialog_id) != DIALOG_TYPE_NONE;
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
                dialog_type(origin.sender_dialog_id) == DIALOG_TYPE_CHANNEL,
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