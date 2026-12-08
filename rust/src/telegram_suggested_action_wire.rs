//! The `SuggestedAction` TL wire
//! (`td/telegram/SuggestedAction.hpp:14-60`): the `store`/`parse` template
//! pair.
//!
//! A `uint32` flag word with two bits (`has_dialog_id = dialog_id != 0`,
//! `has_otherwise_relogin_days = otherwise_relogin_days != 0`; parsing refuses
//! a nonzero higher bit but keeps reading), then `type_` (`Type : int32`, 20
//! values, `Empty = 0`, `Custom = 15`, any `int32` kept verbatim), then the
//! optional dialog id (`int64`), the optional relogin days (`int32`), and —
//! **only when `type_ == Custom`** — `custom_type` (TL string), `title` and
//! `description` (`FormattedText`: TL string + entity vector) and `url` (TL
//! string). Nothing CHECKs.
//!
//! The entity vector reuses `telegram_formatted_text.rs`, which covers the six
//! plain formatting kinds; a Custom title/description carrying any other
//! `MessageEntity::Type` is outside that model.

#![allow(dead_code)]

use crate::telegram_dialog_id::DialogId;
use crate::telegram_formatted_text::FormattedText;
use crate::tl_binary::{TlReader, TlWriter};

/// `SuggestedAction::Type::Custom` (`SuggestedAction.h:33-52`, enum ordinal 15).
pub const SUGGESTED_ACTION_TYPE_CUSTOM: i32 = 15;

/// `td::SuggestedAction` (`SuggestedAction.h:54-61`).
#[derive(Clone, Default, PartialEq, Eq)]
pub struct SuggestedActionWire {
    /// The raw `Type` wire value; any `int32` is kept verbatim.
    pub type_: i32,
    /// Raw packed `DialogId`; `0` means "absent" (no field on the wire).
    pub dialog_id: i64,
    pub otherwise_relogin_days: i32,
    pub custom_type: Vec<u8>,
    pub title: FormattedText,
    pub description: FormattedText,
    pub url: Vec<u8>,
}

impl SuggestedActionWire {
    /// `SuggestedAction::store` (`SuggestedAction.hpp:14-40`): the two
    /// optional-field flags, the type, the two optional scalars and, for
    /// `Custom`, the four string/FormattedText fields.
    pub fn store(&self, writer: &mut TlWriter) {
        let has_dialog_id = self.dialog_id != 0;
        let has_relogin_days = self.otherwise_relogin_days != 0;
        writer.store_uint((has_dialog_id as u32) | ((has_relogin_days as u32) << 1));
        writer.store_int(self.type_);
        if has_dialog_id {
            writer.store_long(self.dialog_id);
        }
        if has_relogin_days {
            writer.store_int(self.otherwise_relogin_days);
        }
        if self.type_ == SUGGESTED_ACTION_TYPE_CUSTOM {
            writer.store_string(&self.custom_type);
            self.title.store(writer);
            self.description.store(writer);
            writer.store_string(&self.url);
        }
    }

    /// `SuggestedAction::parse` (`SuggestedAction.hpp:42-60`): the flag word
    /// (refused above bit 1, but the bits are read first and parsing
    /// continues), the type, the two optional scalars and, for `Custom`, the
    /// four trailing fields.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        let has_dialog_id = flags & 1 != 0;
        let has_relogin_days = flags & 2 != 0;
        if flags & !3 != 0 {
            reader.set_error();
        }
        let type_ = reader.fetch_int();
        let dialog_id = if has_dialog_id { reader.fetch_long() } else { 0 };
        let otherwise_relogin_days = if has_relogin_days { reader.fetch_int() } else { 0 };
        let mut action = SuggestedActionWire {
            type_,
            dialog_id,
            otherwise_relogin_days,
            ..Default::default()
        };
        if type_ == SUGGESTED_ACTION_TYPE_CUSTOM {
            action.custom_type = reader.fetch_string();
            action.title.parse(reader);
            action.description.parse(reader);
            action.url = reader.fetch_string();
        }
        action
    }

    /// `SuggestedAction::dialog_id` as a `DialogId` value.
    pub fn dialog(&self) -> DialogId {
        DialogId::from_int64(self.dialog_id)
    }
}