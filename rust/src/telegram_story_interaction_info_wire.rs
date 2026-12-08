//! The `StoryInteractionInfo` TL wire (`td/telegram/StoryInteractionInfo.hpp:17-80`):
//! the `store`/`parse` template pair.
//!
//! A `uint32` flag word with six bits, in this order: `!recent_viewer_user_ids
//! .empty()`, `reaction_count > 0`, `know_has_viewers` (**constant true**),
//! `has_viewers` (real), `forward_count > 0`, `!reaction_counts.empty()`. Then
//! `view_count` (`int32`) always, then the conditional payload in the same
//! field order: the user-id vector (`int32` count then 8 bytes each, or 4 bytes
//! below `Version::Support64BitIds`), `reaction_count`, `forward_count` and the
//! reaction-count vector (`int32` count then a TL string plus an `int32` per
//! pair). The default object is `04 00 00 00 ff ff ff ff`.
//!
//! `parse` recomputes `has_viewers` only when the constant bit is *clear*:
//! `(view_count > 0 && !has_recent_viewer_user_ids) || reaction_count > 0`.
//!
//! `ReactionType::store` starts with `CHECK(!is_empty())`
//! (`ReactionType.hpp:17-21`), the only abort path.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td::StoryInteractionInfo` (`StoryInteractionInfo.h:26-55`).
#[derive(Clone, Default, PartialEq, Eq, Debug)]
pub struct StoryInteractionInfoWire {
    pub view_count: i32,
    pub recent_viewer_user_ids: Vec<i64>,
    pub reaction_count: i32,
    pub has_viewers: bool,
    pub forward_count: i32,
    pub reaction_counts: Vec<(Vec<u8>, i32)>,
}

impl StoryInteractionInfoWire {
    fn flags(&self) -> u32 {
        ((!self.recent_viewer_user_ids.is_empty()) as u32)
            | ((self.reaction_count > 0) as u32) << 1
            | 1 << 2
            | (self.has_viewers as u32) << 3
            | ((self.forward_count > 0) as u32) << 4
            | ((!self.reaction_counts.is_empty()) as u32) << 5
    }

    /// `StoryInteractionInfo::store` (`StoryInteractionInfo.hpp:17-45`). The
    /// reaction pairs abort on an empty `ReactionType`, exactly like its
    /// `CHECK(!is_empty())`.
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_uint(self.flags());
        writer.store_int(self.view_count);
        if !self.recent_viewer_user_ids.is_empty() {
            writer.store_vector_len(self.recent_viewer_user_ids.len());
            for user_id in &self.recent_viewer_user_ids {
                writer.store_long(*user_id);
            }
        }
        if self.reaction_count > 0 {
            writer.store_int(self.reaction_count);
        }
        if self.forward_count > 0 {
            writer.store_int(self.forward_count);
        }
        if !self.reaction_counts.is_empty() {
            writer.store_vector_len(self.reaction_counts.len());
            for (reaction, count) in &self.reaction_counts {
                assert!(!reaction.is_empty(), "ReactionType::store CHECK(!is_empty())");
                writer.store_string(reaction);
                writer.store_int(*count);
            }
        }
    }

    /// `StoryInteractionInfo::parse` (`StoryInteractionInfo.hpp:48-80`).
    /// `wide_user_ids` picks the `Version::Support64BitIds` branch of
    /// `UserId::parse` (`UserId.h:57-63`).
    pub fn parse(reader: &mut TlReader, wide_user_ids: bool) -> Self {
        let flags = reader.fetch_uint();
        if flags & !0x3f != 0 {
            reader.set_error();
        }
        let view_count = reader.fetch_int();
        let mut recent_viewer_user_ids = Vec::new();
        if flags & 1 != 0 {
            if let Some(count) = reader.fetch_vector_len() {
                recent_viewer_user_ids.reserve(count);
                for _ in 0..count {
                    let user_id = if wide_user_ids { reader.fetch_long() } else { reader.fetch_int() as i64 };
                    recent_viewer_user_ids.push(user_id);
                }
            }
        }
        let reaction_count = if flags & 2 != 0 { reader.fetch_int() } else { 0 };
        let forward_count = if flags & 16 != 0 { reader.fetch_int() } else { 0 };
        let mut reaction_counts = Vec::new();
        if flags & 32 != 0 {
            if let Some(count) = reader.fetch_vector_len() {
                reaction_counts.reserve(count);
                for _ in 0..count {
                    let reaction = reader.fetch_string();
                    let reaction_count = reader.fetch_int();
                    reaction_counts.push((reaction, reaction_count));
                }
            }
        }
        let mut info = StoryInteractionInfoWire {
            view_count,
            recent_viewer_user_ids,
            reaction_count,
            has_viewers: flags & 8 != 0,
            forward_count,
            reaction_counts,
        };
        if flags & 4 == 0 {
            info.has_viewers = (info.view_count > 0 && flags & 1 == 0) || info.reaction_count > 0;
        }
        info
    }
}