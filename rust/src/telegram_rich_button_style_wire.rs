//! The `RichButtonStyle` TL wire (`td/telegram/RichButtonStyle.hpp:14-34`): the
//! `RichButtonStyle::store`/`parse` template pair.
//!
//! Wire: a `uint32` flag word with one bit -- `has_type = type_ != Type::Default`
//! (only bit 0 is set; parsing refuses any higher bit but, like every
//! `END_PARSE_FLAGS`, keeps reading on zeros) -- then, only when `has_type`, the
//! `type_` (`Type : int32`, `{Default=0, Primary=1, Danger=2, Success=3,
//! Link=4}`) as a raw `int32`.
//!
//! The flag is DERIVED from `type_` on every `store` (it is not a member), so a
//! non-canonical wire (`has_type = 1` with `type = 0`, or an error that leaves
//! `type = 0`) re-stores as the default object: a zero flag word and no type
//! field. Nothing CHECKs.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `RichButtonStyle::Type` values (`RichButtonStyle.h:25`).
pub const TYPE_DEFAULT: i32 = 0;
pub const TYPE_PRIMARY: i32 = 1;
pub const TYPE_DANGER: i32 = 2;
pub const TYPE_SUCCESS: i32 = 3;
pub const TYPE_LINK: i32 = 4;

/// `td::RichButtonStyle` (`RichButtonStyle.h:24-26`): the `Type type_` member,
/// kept as its raw `int32` wire value. The default is `Type::Default` (0).
#[derive(Clone, Copy, PartialEq, Eq, Debug, Default)]
pub struct RichButtonStyleWire {
    pub type_: i32,
}

impl RichButtonStyleWire {
    /// `RichButtonStyle::store` (`RichButtonStyle.hpp:14-22`): the derived
    /// `has_type` flag, then `type_` only when set.
    pub fn store(&self, writer: &mut TlWriter) {
        let has_type = self.type_ != TYPE_DEFAULT;
        writer.store_uint(if has_type { 1 } else { 0 });
        if has_type {
            writer.store_int(self.type_);
        }
    }

    /// `RichButtonStyle::parse` (`RichButtonStyle.hpp:24-34`): the flag word
    /// (refused above bit 0, but the bit is read first and parsing continues),
    /// then `type_` only when `has_type`.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        let has_type = flags & 1 != 0;
        if flags & !1 != 0 {
            reader.set_error();
        }
        let type_ = if has_type { reader.fetch_int() } else { TYPE_DEFAULT };
        Self { type_ }
    }
}