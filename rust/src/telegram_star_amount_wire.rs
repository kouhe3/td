//! The `StarAmount` TL wire (`td/telegram/StarAmount.hpp:14-24`): the
//! `StarAmount::store`/`parse` template pair.
//!
//! Wire: `star_count_` (`int64`) then `nanostar_count_` (`int32`) -- no flag
//! word, no validation, so the empty object is 12 bytes. Nothing CHECKs.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td::StarAmount` (`td/telegram/StarAmount.h:26-27`): `star_count_` and
/// `nanostar_count_`.
#[derive(Clone, Copy, PartialEq, Eq, Debug, Default)]
pub struct StarAmountWire {
    pub star_count: i64,
    pub nanostar_count: i32,
}

impl StarAmountWire {
    /// `StarAmount::store` (`StarAmount.hpp:14-18`): `star_count_` (int64),
    /// `nanostar_count_` (int32).
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_long(self.star_count);
        writer.store_int(self.nanostar_count);
    }

    /// `StarAmount::parse` (`StarAmount.hpp:20-24`): the two fields in order,
    /// no validation.
    pub fn parse(reader: &mut TlReader) -> Self {
        let star_count = reader.fetch_long();
        let nanostar_count = reader.fetch_int();
        StarAmountWire { star_count, nanostar_count }
    }
}