//! `td/telegram/InlineKeyboardButton.hpp:18-100` and
//! `td/telegram/KeyboardButtonStyle.hpp:14-46`: the `store`/`parse` templates.
//!
//! `store` always writes a `uint32` of five flags (`STORE_FLAG` order: has_id,
//! has_user_id, has_forward_text, has_data, has_style), then `type_` (`int32`),
//! the optional `id_` (`int64`), the optional `user_id_` (`int64`), `text_`,
//! and the optional `forward_text_` / `data_` strings and style. The style is a
//! `uint32` of two flags (type, icon custom emoji id) plus the optional `int32`
//! type and `int64` emoji id.
//!
//! `parse` has two layouts: at `Version::AddKeyboardButtonFlags` (35) and above
//! it reads the flag word; below it reads `type_`, an `id_` only for
//! `Type::UrlAuth` (`int64` from `Support64BitIds` (33), `int32` below), then
//! `text_` and `data_` unconditionally. `store` is version-independent, so an
//! old-layout wire re-stores in the flag layout.
//!
//! Nothing here is validated: `type_` is a raw `int32` on both sides, and a
//! `Style` type above its enum range is written back as-is.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td/telegram/InlineKeyboardButton.h:27-40`.
pub const TYPE_URL: i32 = 0;
pub const TYPE_URL_AUTH: i32 = 6;

/// `td/telegram/Version.h:34-35`.
pub const SUPPORT_64_BIT_IDS: i32 = 33;
pub const ADD_KEYBOARD_BUTTON_FLAGS: i32 = 35;

/// `Version::Next - 1`, the version `p` parses with.
pub const CURRENT_VERSION: i32 = 61;

/// `td/telegram/UserId.h:23`.
pub const MAX_USER_ID: i64 = (1 << 40) - 1;

/// `td/telegram/KeyboardButtonStyle.hpp:14-46`.
#[derive(Clone, Default)]
pub struct KeyboardButtonStyle {
    pub type_: i32,
    pub icon_custom_emoji_id: i64,
}

impl KeyboardButtonStyle {
    /// `is_default()` (`KeyboardButtonStyle.h:48-50`).
    pub fn is_default(&self) -> bool {
        self.type_ == 0 && self.icon_custom_emoji_id == 0
    }

    pub fn store(&self, writer: &mut TlWriter) {
        let has_type = self.type_ != 0;
        let has_icon_custom_emoji_id = self.icon_custom_emoji_id != 0;
        let mut flags = 0u32;
        if has_type {
            flags |= 1;
        }
        if has_icon_custom_emoji_id {
            flags |= 2;
        }
        writer.store_uint(flags);
        if has_type {
            writer.store_int(self.type_);
        }
        if has_icon_custom_emoji_id {
            writer.store_long(self.icon_custom_emoji_id);
        }
    }

    pub fn parse(reader: &mut TlReader) -> KeyboardButtonStyle {
        let flags = reader.fetch_uint();
        let has_type = flags & 1 != 0;
        let has_icon_custom_emoji_id = flags & 2 != 0;
        if flags & !0x3 != 0 {
            reader.set_error();
        }
        let mut style = KeyboardButtonStyle::default();
        if has_type {
            style.type_ = reader.fetch_int();
        }
        if has_icon_custom_emoji_id {
            style.icon_custom_emoji_id = reader.fetch_long();
        }
        style
    }
}

#[derive(Clone, Default)]
pub struct InlineKeyboardButton {
    pub type_: i32,
    pub id_: i64,
    pub user_id_: i64,
    pub text_: Vec<u8>,
    pub forward_text_: Vec<u8>,
    pub data_: Vec<u8>,
    pub style_: KeyboardButtonStyle,
}

/// `UserId::is_valid()` (`UserId.h:36-38`).
pub fn is_valid_user_id(id: i64) -> bool {
    0 < id && id <= MAX_USER_ID
}

impl InlineKeyboardButton {
    /// `InlineKeyboardButton.hpp:18-50`.
    pub fn store(&self, writer: &mut TlWriter) {
        let has_id = self.id_ != 0;
        let has_user_id = is_valid_user_id(self.user_id_);
        let has_forward_text = !self.forward_text_.is_empty();
        let has_data = !self.data_.is_empty();
        let has_style = !self.style_.is_default();
        let mut flags = 0u32;
        for (index, flag) in [has_id, has_user_id, has_forward_text, has_data, has_style].iter().enumerate() {
            if *flag {
                flags |= 1 << index;
            }
        }
        writer.store_uint(flags);
        writer.store_int(self.type_);
        if has_id {
            writer.store_long(self.id_);
        }
        if has_user_id {
            writer.store_long(self.user_id_);
        }
        writer.store_string(&self.text_);
        if has_forward_text {
            writer.store_string(&self.forward_text_);
        }
        if has_data {
            writer.store_string(&self.data_);
        }
        if has_style {
            self.style_.store(writer);
        }
    }

    /// `InlineKeyboardButton.hpp:52-98`, both layouts.
    pub fn parse(reader: &mut TlReader, version: i32) -> InlineKeyboardButton {
        let mut button = InlineKeyboardButton::default();
        if version >= ADD_KEYBOARD_BUTTON_FLAGS {
            let flags = reader.fetch_uint();
            let has_id = flags & 1 != 0;
            let has_user_id = flags & 2 != 0;
            let has_forward_text = flags & 4 != 0;
            let has_data = flags & 8 != 0;
            let has_style = flags & 16 != 0;
            if flags & !0x1f != 0 {
                reader.set_error();
            }
            button.type_ = reader.fetch_int();
            if has_id {
                button.id_ = reader.fetch_long();
            }
            if has_user_id {
                button.user_id_ = reader.fetch_long();
            }
            button.text_ = reader.fetch_string();
            if has_forward_text {
                button.forward_text_ = reader.fetch_string();
            }
            if has_data {
                button.data_ = reader.fetch_string();
            }
            if has_style {
                button.style_ = KeyboardButtonStyle::parse(reader);
            }
        } else {
            button.type_ = reader.fetch_int();
            if button.type_ == TYPE_URL_AUTH {
                button.id_ = if version >= SUPPORT_64_BIT_IDS {
                    reader.fetch_long()
                } else {
                    reader.fetch_int() as i64
                };
            }
            button.text_ = reader.fetch_string();
            button.data_ = reader.fetch_string();
        }
        button
    }
}