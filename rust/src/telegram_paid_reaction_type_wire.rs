//! The `PaidReactionType` TL wire (`td/telegram/PaidReactionType.hpp:14-34`):
//! the `PaidReactionType::store`/`parse` template pair.
//!
//! Wire: a `uint32` flag word with one **derived** bit
//! (`has_dialog_id = dialog_id_.is_valid()`; parsing refuses a nonzero higher
//! bit but keeps reading on zeros), then `type_` (`Type : int32`,
//! `{Regular=0, Anonymous=1, Dialog=2}`, any `int32` is kept verbatim), then
//! `dialog_id_` (`int64`) only when `has_dialog_id`.
//!
//! The flag is DERIVED from `dialog_id_` on every `store` (it is not a member),
//! and `dialog_id_` is only read when the flag is set, so a non-canonical wire
//! (`has_dialog_id = 1` with an invalid id) re-stores with a zero flag word and
//! no dialog field. `type_` never feeds the flag: `Regular` with a valid dialog
//! id still stores the id. `DialogId::is_valid()` is `get_type() != None`: a
//! positive id must be `1 .. 2^40-1`; a negative id is valid iff it reaches the
//! monoforum lower bound `-4e12`, whose branch also catches `ZERO_CHANNEL_ID`
//! and `ZERO_SECRET_CHAT_ID`. Nothing CHECKs.

#![allow(dead_code)]

use crate::telegram_dialog_id::DialogId;
use crate::tl_binary::{TlReader, TlWriter};

/// `PaidReactionType::Type` values (`PaidReactionType.h:26`).
pub const TYPE_REGULAR: i32 = 0;
pub const TYPE_ANONYMOUS: i32 = 1;
pub const TYPE_DIALOG: i32 = 2;

/// `td::PaidReactionType` (`PaidReactionType.h:26-28`): `type_` and
/// `dialog_id_`.
#[derive(Clone, Copy, PartialEq, Eq, Debug, Default)]
pub struct PaidReactionTypeWire {
    /// The raw `Type` wire value; any `int32` is kept verbatim.
    pub type_: i32,
    /// The raw packed `DialogId` value; any `int64` is kept verbatim.
    pub dialog_id: i64,
}

impl PaidReactionTypeWire {
    /// `PaidReactionType::store` (`PaidReactionType.hpp:14-23`): the derived
    /// `has_dialog_id` flag, `type_`, then `dialog_id_` only when valid.
    pub fn store(&self, writer: &mut TlWriter) {
        let has_dialog_id = DialogId::from_int64(self.dialog_id).is_valid();
        writer.store_uint(if has_dialog_id { 1 } else { 0 });
        writer.store_int(self.type_);
        if has_dialog_id {
            writer.store_long(self.dialog_id);
        }
    }

    /// `PaidReactionType::parse` (`PaidReactionType.hpp:25-34`): the flag word
    /// (refused above bit 0, but the bit is read first and parsing continues),
    /// `type_`, then `dialog_id_` only when `has_dialog_id`.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        let has_dialog_id = flags & 1 != 0;
        if flags & !1 != 0 {
            reader.set_error();
        }
        let type_ = reader.fetch_int();
        let dialog_id = if has_dialog_id { reader.fetch_long() } else { 0 };
        PaidReactionTypeWire { type_, dialog_id }
    }
}