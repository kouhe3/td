//! `td/telegram/KeyboardButton.hpp:18-55` and its nested
//! `td/telegram/RequestedDialogType.hpp:14-97`: the `store`/`parse` templates.
//!
//! `KeyboardButton` wire: a `uint32` of three computed flags (has_url,
//! has_requested_dialog_type = the pointer is non-null, has_style = the style
//! is not default), then `type_` (`int32`), `text_` (string), the optional
//! `url_`, the optional `RequestedDialogType` (the `unique_ptr` overload writes
//! the object with no null marker) and the optional style. `parse` has the
//! `Version::AddKeyboardButtonFlags` (35) split: below it only `type_` and
//! `text_` are read.
//!
//! `RequestedDialogType` wire: a `uint32` of fifteen flags — ten copied,
//! `has_max_quantity = max_quantity_ != 1`, `has_suggested_name` and
//! `has_suggested_username` from the strings — then `type_` (`int32`),
//! `button_id_` (`int32`), two optional `AdministratorRights` payloads,
//! `max_quantity_` (`int32`) and the two suggested strings. The two rights
//! payloads are **unmeasured here**: the probe never sets those bits, and the
//! Rust side refuses a wire that does instead of silently skipping them.

#![allow(dead_code)]

use crate::telegram_inline_keyboard_button::KeyboardButtonStyle;
use crate::tl_binary::{TlReader, TlWriter};

/// `td/telegram/Version.h:35`.
pub const ADD_KEYBOARD_BUTTON_FLAGS: i32 = 35;
pub const CURRENT_VERSION: i32 = 61;

/// `td/telegram/RequestedDialogType.h:19`: `User`, `Group`, `Channel`, `CreateBot`.
pub const TYPE_USER: i32 = 0;
pub const TYPE_GROUP: i32 = 1;
pub const TYPE_CHANNEL: i32 = 2;
pub const TYPE_CREATE_BOT: i32 = 3;

#[derive(Clone)]
pub struct RequestedDialogType {
    pub type_: i32,
    pub button_id: i32,
    pub max_quantity: i32,
    pub restrict_is_bot: bool,
    pub is_bot: bool,
    pub restrict_is_premium: bool,
    pub is_premium: bool,
    pub restrict_is_forum: bool,
    pub is_forum: bool,
    pub bot_is_participant: bool,
    pub restrict_has_username: bool,
    pub has_username: bool,
    pub is_created: bool,
    pub restrict_user_administrator_rights: bool,
    pub restrict_bot_administrator_rights: bool,
    pub suggested_name: Vec<u8>,
    pub suggested_username: Vec<u8>,
}

impl Default for RequestedDialogType {
    fn default() -> Self {
        RequestedDialogType {
            type_: TYPE_USER,
            button_id: 0,
            max_quantity: 1,
            restrict_is_bot: false,
            is_bot: false,
            restrict_is_premium: false,
            is_premium: false,
            restrict_is_forum: false,
            is_forum: false,
            bot_is_participant: false,
            restrict_has_username: false,
            has_username: false,
            is_created: false,
            restrict_user_administrator_rights: false,
            restrict_bot_administrator_rights: false,
            suggested_name: Vec::new(),
            suggested_username: Vec::new(),
        }
    }
}

impl RequestedDialogType {
    pub fn store(&self, writer: &mut TlWriter) {
        // The AdministratorRights payloads are unmeasured, so refuse to guess.
        assert!(
            !self.restrict_user_administrator_rights && !self.restrict_bot_administrator_rights,
            "RequestedDialogType administrator rights are unmeasured"
        );
        let has_max_quantity = self.max_quantity != 1;
        let has_suggested_name = !self.suggested_name.is_empty();
        let has_suggested_username = !self.suggested_username.is_empty();
        let mut flags = 0u32;
        for (index, flag) in [
            self.restrict_is_bot,
            self.is_bot,
            self.restrict_is_premium,
            self.is_premium,
            self.restrict_is_forum,
            self.is_forum,
            self.bot_is_participant,
            self.restrict_has_username,
            self.has_username,
            self.is_created,
            self.restrict_user_administrator_rights,
            self.restrict_bot_administrator_rights,
            has_max_quantity,
            has_suggested_name,
            has_suggested_username,
        ]
        .iter()
        .enumerate()
        {
            if *flag {
                flags |= 1 << index;
            }
        }
        writer.store_uint(flags);
        writer.store_int(self.type_);
        writer.store_int(self.button_id);
        if has_max_quantity {
            writer.store_int(self.max_quantity);
        }
        if has_suggested_name {
            writer.store_string(&self.suggested_name);
        }
        if has_suggested_username {
            writer.store_string(&self.suggested_username);
        }
    }

    pub fn parse(reader: &mut TlReader) -> RequestedDialogType {
        let flags = reader.fetch_uint();
        let has_max_quantity = flags & (1 << 12) != 0;
        let has_suggested_name = flags & (1 << 13) != 0;
        let has_suggested_username = flags & (1 << 14) != 0;
        if flags & !0x7fff != 0 {
            reader.set_error();
        }
        // The two AdministratorRights payloads are unmeasured.
        assert!(
            flags & ((1 << 10) | (1 << 11)) == 0,
            "RequestedDialogType administrator rights are unmeasured"
        );
        let mut requested = RequestedDialogType {
            restrict_is_bot: flags & 1 != 0,
            is_bot: flags & 2 != 0,
            restrict_is_premium: flags & 4 != 0,
            is_premium: flags & 8 != 0,
            restrict_is_forum: flags & 16 != 0,
            is_forum: flags & 32 != 0,
            bot_is_participant: flags & 64 != 0,
            restrict_has_username: flags & 128 != 0,
            has_username: flags & 256 != 0,
            is_created: flags & 512 != 0,
            ..Default::default()
        };
        requested.type_ = reader.fetch_int();
        requested.button_id = reader.fetch_int();
        if has_max_quantity {
            requested.max_quantity = reader.fetch_int();
        }
        if has_suggested_name {
            requested.suggested_name = reader.fetch_string();
        }
        if has_suggested_username {
            requested.suggested_username = reader.fetch_string();
        }
        requested
    }
}

/// `td/telegram/KeyboardButton.h:22-31`.
pub const BUTTON_TEXT: i32 = 0;
pub const BUTTON_WEB_VIEW: i32 = 5;
pub const BUTTON_REQUEST_DIALOG: i32 = 7;

#[derive(Clone, Default)]
pub struct KeyboardButton {
    pub type_: i32,
    pub style: KeyboardButtonStyle,
    pub text: Vec<u8>,
    pub url: Vec<u8>,
    pub requested_dialog_type: Option<RequestedDialogType>,
}

impl KeyboardButton {
    pub fn store(&self, writer: &mut TlWriter) {
        let has_url = !self.url.is_empty();
        let has_requested_dialog_type = self.requested_dialog_type.is_some();
        let has_style = !self.style.is_default();
        let mut flags = 0u32;
        if has_url {
            flags |= 1;
        }
        if has_requested_dialog_type {
            flags |= 2;
        }
        if has_style {
            flags |= 4;
        }
        writer.store_uint(flags);
        writer.store_int(self.type_);
        writer.store_string(&self.text);
        if has_url {
            writer.store_string(&self.url);
        }
        if let Some(requested) = &self.requested_dialog_type {
            requested.store(writer);
        }
        if has_style {
            self.style.store(writer);
        }
    }

    pub fn parse(reader: &mut TlReader, version: i32) -> KeyboardButton {
        let mut button = KeyboardButton::default();
        let (has_url, has_requested_dialog_type, has_style) = if version >= ADD_KEYBOARD_BUTTON_FLAGS {
            let flags = reader.fetch_uint();
            if flags & !0x7 != 0 {
                reader.set_error();
            }
            (flags & 1 != 0, flags & 2 != 0, flags & 4 != 0)
        } else {
            (false, false, false)
        };
        button.type_ = reader.fetch_int();
        button.text = reader.fetch_string();
        if has_url {
            button.url = reader.fetch_string();
        }
        if has_requested_dialog_type {
            button.requested_dialog_type = Some(RequestedDialogType::parse(reader));
        }
        if has_style {
            button.style = KeyboardButtonStyle::parse(reader);
        }
        button
    }
}