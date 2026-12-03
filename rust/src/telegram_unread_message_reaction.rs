//! `td/telegram/MessageReaction.hpp:80-98`: the `store`/`parse` templates of
//! `UnreadMessageReaction`.
//!
//! Wire: a `uint32` flags word with a single declared bit `is_big_`, the
//! `reaction_type_` (one TL string — `""` / an emoji / `#` + base64 / `$`) and
//! the `sender_dialog_id_` (a bare `int64`).
//!
//! `ReactionType::store` starts with `CHECK(!is_empty())` (`ReactionType.hpp:18`),
//! so an empty reaction cannot be written at all. `parse` checks it only after
//! both fields and fails with "Invalid unread message reaction" at the position
//! it reached, so a rejected object can never be stored back.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td/telegram/MessageReaction.h:124-149`.
#[derive(Clone, Default)]
pub struct UnreadMessageReaction {
    pub is_big: bool,
    pub reaction: Vec<u8>,
    pub sender_dialog_id: i64,
}

impl UnreadMessageReaction {
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_uint(u32::from(self.is_big));
        // `ReactionType::store`: `CHECK(!is_empty())`.
        assert!(!self.reaction.is_empty(), "ReactionType::store CHECK(!is_empty()) failed");
        writer.store_string(&self.reaction);
        writer.store_long(self.sender_dialog_id);
    }

    pub fn parse(reader: &mut TlReader) -> UnreadMessageReaction {
        let flags = reader.fetch_uint();
        if flags & !1 != 0 {
            reader.set_error();
        }
        let mut unread_reaction =
            UnreadMessageReaction { is_big: flags & 1 != 0, reaction: reader.fetch_string(), ..Default::default() };
        unread_reaction.sender_dialog_id = reader.fetch_long();
        if unread_reaction.reaction.is_empty() {
            reader.set_error();
        }
        unread_reaction
    }
}