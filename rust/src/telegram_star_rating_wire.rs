//! The `StarRating` TL wire (`td/telegram/StarRating.hpp:14-27`): the
//! `StarRating::store`/`parse` template pair.
//!
//! Wire: a `uint32` flag word with one bit (`is_maximum_level_reached_`, a real
//! stored member; parsing refuses a nonzero higher bit but keeps reading on
//! zeros), then `level_` (`int32`), `star_count_` (`int64`),
//! `current_level_star_count_` (`int64`), `next_level_star_count_` (`int64`).
//! No validation, so the default object is `4 + 4 + 8 + 8 + 8 = 32` bytes.
//!
//! The flag is a real stored member (not derived), so it round-trips verbatim.
//! Nothing CHECKs.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td::StarRating` (`StarRating.h:18-22`).
#[derive(Clone, Copy, PartialEq, Eq, Debug, Default)]
pub struct StarRatingWire {
    pub is_maximum_level_reached: bool,
    pub level: i32,
    pub star_count: i64,
    pub current_level_star_count: i64,
    pub next_level_star_count: i64,
}

impl StarRatingWire {
    /// `StarRating::store` (`StarRating.hpp:14-21`).
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_uint(if self.is_maximum_level_reached { 1 } else { 0 });
        writer.store_int(self.level);
        writer.store_long(self.star_count);
        writer.store_long(self.current_level_star_count);
        writer.store_long(self.next_level_star_count);
    }

    /// `StarRating::parse` (`StarRating.hpp:23-34`): the flag word (refused above
    /// bit 0, but the bit is read first and parsing continues), then the four
    /// scalars, no validation.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        let is_maximum_level_reached = flags & 1 != 0;
        if flags & !1 != 0 {
            reader.set_error();
        }
        let level = reader.fetch_int();
        let star_count = reader.fetch_long();
        let current_level_star_count = reader.fetch_long();
        let next_level_star_count = reader.fetch_long();
        StarRatingWire {
            is_maximum_level_reached,
            level,
            star_count,
            current_level_star_count,
            next_level_star_count,
        }
    }
}