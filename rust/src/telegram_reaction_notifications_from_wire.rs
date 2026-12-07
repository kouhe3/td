//! The `ReactionNotificationsFrom` TL wire
//! (`td/telegram/ReactionNotificationsFrom.hpp:14-28`): the
//! `ReactionNotificationsFrom::store`/`parse` template pair.
//!
//! Wire: a `uint32` flag word with no bits set (`BEGIN_STORE_FLAGS()` /
//! `END_STORE_FLAGS()` with no `STORE_FLAG`, so it is always zero and refused if
//! nonzero on parse -- but parsing continues on zeros), then `type_`
//! (`Type : int32`, `{None=0, Contacts=1, All=2}`).
//!
//! `td::parse` on an enum is a raw `static_cast` (`tl_helpers.h:243-248`) with no
//! range check, so any `int32` type value -- including one outside the enum -- is
//! accepted and re-stored verbatim. Nothing CHECKs.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `ReactionNotificationsFrom::Type` values (`ReactionNotificationsFrom.h:25`).
pub const TYPE_NONE: i32 = 0;
pub const TYPE_CONTACTS: i32 = 1;
pub const TYPE_ALL: i32 = 2;

/// `td::ReactionNotificationsFrom` (`ReactionNotificationsFrom.h:24-26`): the
/// `Type type_` member, kept as its raw `int32` wire value (any value is valid
/// after a parse).
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub struct ReactionNotificationsFromWire {
    pub type_: i32,
}

impl Default for ReactionNotificationsFromWire {
    fn default() -> Self {
        // The C++ default member initialiser is `Type::Contacts`.
        Self { type_: TYPE_CONTACTS }
    }
}

impl ReactionNotificationsFromWire {
    /// `ReactionNotificationsFrom::store`
    /// (`ReactionNotificationsFrom.hpp:14-19`): the zero flag word, then `type_`.
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_uint(0);
        writer.store_int(self.type_);
    }

    /// `ReactionNotificationsFrom::parse`
    /// (`ReactionNotificationsFrom.hpp:21-28`): the flag word (refused if
    /// nonzero, but parsing continues), then the raw `type_`.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        if flags != 0 {
            reader.set_error();
        }
        let type_ = reader.fetch_int();
        Self { type_ }
    }
}