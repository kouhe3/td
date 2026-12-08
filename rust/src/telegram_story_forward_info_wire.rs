//! The `StoryForwardInfo` TL wire (`td/telegram/StoryForwardInfo.hpp:17-56`):
//! the `store`/`parse` template pair.
//!
//! A `uint32` flag word with four bits, in this order: `dialog_id` valid,
//! `story_id > 0`, `!sender_name.empty()` (three derived bits) and
//! `is_modified` (the one real flag, no payload). Then the conditional payload
//! in the same field order: `dialog_id` (`int64`), `story_id` (`int32`) and
//! `sender_name` (TL string). The default object is four zero bytes.
//!
//! No parse tail (no `validate()`, no recompute), no versioned field
//! (`DialogId::parse` and `StoryId::parse` never look at the parser version),
//! no CHECK: nothing aborts here.

#![allow(dead_code)]

use crate::telegram_dialog_id::DialogId;
use crate::tl_binary::{TlReader, TlWriter};

/// `td::StoryForwardInfo` (`StoryForwardInfo.h:26-46`).
#[derive(Clone, Default, PartialEq, Eq, Debug)]
pub struct StoryForwardInfoWire {
    pub dialog_id: i64,
    pub story_id: i32,
    pub sender_name: Vec<u8>,
    pub is_modified: bool,
}

impl StoryForwardInfoWire {
    fn flags(&self) -> u32 {
        (DialogId::from_int64(self.dialog_id).is_valid() as u32)
            | ((self.story_id > 0) as u32) << 1
            | ((!self.sender_name.is_empty()) as u32) << 2
            | (self.is_modified as u32) << 3
    }

    /// `StoryForwardInfo::store` (`StoryForwardInfo.hpp:17-36`).
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_uint(self.flags());
        if DialogId::from_int64(self.dialog_id).is_valid() {
            writer.store_long(self.dialog_id);
        }
        if self.story_id > 0 {
            writer.store_int(self.story_id);
        }
        if !self.sender_name.is_empty() {
            writer.store_string(&self.sender_name);
        }
    }

    /// `StoryForwardInfo::parse` (`StoryForwardInfo.hpp:40-56`): the flag word
    /// (bits above the fourth record an error and parsing continues on zeros),
    /// then each payload by its bit. `is_modified` comes straight from bit3.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        if flags & !0xf != 0 {
            reader.set_error();
        }
        let dialog_id = if flags & 1 != 0 { reader.fetch_long() } else { 0 };
        let story_id = if flags & 2 != 0 { reader.fetch_int() } else { 0 };
        let sender_name = if flags & 4 != 0 { reader.fetch_string() } else { Vec::new() };
        StoryForwardInfoWire { dialog_id, story_id, sender_name, is_modified: flags & 8 != 0 }
    }
}