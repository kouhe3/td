//! The `ToDoCompletion` TL wire (`td/telegram/ToDoCompletion.hpp:14-41`): the
//! `ToDoCompletion::store`/`parse` template pair.
//!
//! Wire: a `uint32` flag word with one bit -- `is_completed_by_dialog =
//! completed_by_dialog_id_.get_type() != DialogType::User` (only bit 0 is set,
//! and parsing refuses any higher bit) -- then `id_` (`int32`), then
//! `completed_by_dialog_id_` (an `int64`), then `date_` (`int32`). The two
//! store branches (`DialogId::store` vs `UserId::store`) both emit the same
//! `store_long`: the raw id value.
//!
//! `DialogId::parse` is a plain `fetch_long` (`DialogId.h:100-104`), but
//! `UserId::parse` is version-dependent (`UserId.h:57-65`): at
//! `Version::Support64BitIds` (32) and above it reads an `int64` (the probe
//! parser reports `Next - 1`), so both branches read 8 bytes.
//!
//! Two asymmetries matter:
//!   * the flag is DERIVED from the raw id on every `store` (it is not a stored
//!     member), so a non-canonical wire (`flag = 1` with an id in the User
//!     range, or `flag = 0` with an invalid id) re-stores with a flipped flag;
//!   * the user branch builds `DialogId(UserId)`, whose constructor zeroes an
//!     invalid user id (`DialogId.cpp:70-76`), so `flag = 0` with an id outside
//!     `0 < id <= MAX_USER_ID` parses to `completed_by = 0` and re-stores as the
//!     dialog branch (`flag = 1`).
//!
//! Nothing CHECKs on either path: `get_user_id()` is reached only when
//! `get_type() == User`.

#![allow(dead_code)]

use crate::telegram_message_entity_wire::MAX_USER_ID;
use crate::tl_binary::{TlReader, TlWriter};

/// `UserId::is_valid` (`UserId.h:36-38`): `0 < id <= MAX_USER_ID`.
pub fn is_valid_user(id: i64) -> bool {
    0 < id && id <= MAX_USER_ID
}

/// `is_completed_by_dialog = completed_by_dialog_id_.get_type() != DialogType::User`
/// (`ToDoCompletion.hpp:15`). `get_type()` is `User` exactly when the raw id is
/// a valid user id (`DialogId.cpp:20-44`), so every other value -- including 0
/// and negatives -- takes the dialog branch.
pub fn is_completed_by_dialog(completed_by: i64) -> bool {
    !is_valid_user(completed_by)
}

/// `td::ToDoCompletion` (`td/telegram/ToDoCompletion.h:29-32`): `id_`,
/// `completed_by_dialog_id_`, `date_`.
#[derive(Clone, Copy, PartialEq, Eq, Debug, Default)]
pub struct ToDoCompletionWire {
    pub id: i32,
    /// The raw `completed_by_dialog_id_` value (a `DialogId`, i.e. `int64`).
    pub completed_by: i64,
    pub date: i32,
}

impl ToDoCompletionWire {
    /// `ToDoCompletion::store` (`ToDoCompletion.hpp:14-25`): the derived flag,
    /// `id_`, the raw `int64` (both branches write the same value), `date_`.
    pub fn store(&self, writer: &mut TlWriter) {
        let is_dialog = is_completed_by_dialog(self.completed_by);
        writer.store_uint(if is_dialog { 1 } else { 0 });
        writer.store_int(self.id);
        writer.store_long(self.completed_by);
        writer.store_int(self.date);
    }

    /// `ToDoCompletion::parse` (`ToDoCompletion.hpp:27-41`): the flag word
    /// (refused above bit 0, but the bit is assigned first and parsing
    /// continues), `id_`, the `int64`, `date_`. The user branch zeroes an
    /// invalid user id.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        let is_dialog = flags & 1 != 0;
        if flags & !1 != 0 {
            reader.set_error();
        }
        let id = reader.fetch_int();
        let raw = reader.fetch_long();
        let completed_by = if is_dialog || is_valid_user(raw) { raw } else { 0 };
        let date = reader.fetch_int();
        ToDoCompletionWire { id, completed_by, date }
    }
}