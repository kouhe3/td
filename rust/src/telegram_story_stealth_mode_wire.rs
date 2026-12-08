//! The `StoryStealthMode` TL wire
//! (`td/telegram/StoryStealthMode.hpp:14-47`): the `store`/`parse` template
//! pair, plus the pure `get_update_date`.
//!
//! Wire: a `uint32` flag word with two **derived** bits
//! (`has_active_until_date = active_until_date != 0`,
//! `has_cooldown_until_date = cooldown_until_date != 0`; parsing refuses a
//! nonzero higher bit but keeps reading), then the two `int32` dates in that
//! order, each only when its bit is set. The default object is 4 zero bytes;
//! `store` is version-independent. Nothing CHECKs.
//!
//! `update()` needs `G()->unix_time()`; `get_update_date` is pure: the minimum
//! of the two positive dates, the other positive one, or 0.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td::StoryStealthMode` (`StoryStealthMode.h:18-19`).
#[derive(Clone, Copy, Default, PartialEq, Eq, Debug)]
pub struct StoryStealthModeWire {
    pub active_until_date: i32,
    pub cooldown_until_date: i32,
}

impl StoryStealthModeWire {
    /// `StoryStealthMode::store` (`StoryStealthMode.hpp:14-27`): the two
    /// derived flags, then each date only when nonzero.
    pub fn store(&self, writer: &mut TlWriter) {
        let has_active = self.active_until_date != 0;
        let has_cooldown = self.cooldown_until_date != 0;
        let flags = (has_active as u32) | ((has_cooldown as u32) << 1);
        writer.store_uint(flags);
        if has_active {
            writer.store_int(self.active_until_date);
        }
        if has_cooldown {
            writer.store_int(self.cooldown_until_date);
        }
    }

    /// `StoryStealthMode::parse` (`StoryStealthMode.hpp:29-47`): the flag word
    /// (refused above bit 1, but the bits are read first and parsing continues),
    /// then each date only when its bit is set.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        let has_active = flags & 1 != 0;
        let has_cooldown = flags & 2 != 0;
        if flags & !3 != 0 {
            reader.set_error();
        }
        let active_until_date = if has_active { reader.fetch_int() } else { 0 };
        let cooldown_until_date = if has_cooldown { reader.fetch_int() } else { 0 };
        StoryStealthModeWire { active_until_date, cooldown_until_date }
    }

    /// `StoryStealthMode::get_update_date` (`StoryStealthMode.cpp:32-43`):
    /// positive dates only; the earlier one wins.
    pub fn get_update_date(&self) -> i32 {
        if self.active_until_date > 0 {
            if self.cooldown_until_date > 0 {
                return self.active_until_date.min(self.cooldown_until_date);
            }
            return self.active_until_date;
        }
        if self.cooldown_until_date > 0 {
            return self.cooldown_until_date;
        }
        0
    }
}