//! `td/telegram/ChatTheme.cpp`: the drivable half -- the static `emoji`
//! factory, `is_default`/`is_gift`, `get_chat_theme_object`'s Default/Emoji
//! branches, `operator==` and `operator<<`.
//!
//! The Gift branch is out of scope: both the wire constructor and
//! `get_gift_chat_theme_object` build a `StarGift`/`ThemeSettings` from a live
//! `Td`. `add_dependencies` is out of scope too, and `store`/`parse` are
//! **blocked**: `StarGift::store/parse` read `storer/parser.context()->td()`
//! and `BackgroundInfo` needs the concrete `LogEventStorerCalcLength&`, so the
//! templates cannot be instantiated without a live `Global` (F477).
//!
//!   * `emoji("")` leaves the Default type; a non-empty string becomes Emoji
//!     with the bytes moved in unvalidated;
//!   * `is_default`/`is_gift` are the two `type_` comparisons;
//!   * the object getter is `None` for Default and `chatThemeEmoji(name)` for
//!     Emoji;
//!   * the printer is `default` or `emoji <bytes>` (no quotes);
//!   * `==` conjoins type, emoji, star_gift, light and dark -- with the Gift
//!     branch unreachable here, the defaulted `StarGift`/`ThemeSettings` on
//!     both sides make it `type && emoji`.

#![allow(dead_code)]

use crate::telegram_dependencies::Dependencies;

/// `td::td_api::chatThemeEmoji::ID`.
pub const CHAT_THEME_EMOJI_ID: i32 = -1863920197;

#[derive(Clone, Copy, Default, PartialEq, Eq, Debug)]
pub enum ChatThemeType {
    #[default]
    Default,
    Emoji,
}

#[derive(Clone, Default, PartialEq, Eq, Debug)]
pub struct ChatTheme {
    pub type_: ChatThemeType,
    pub emoji: Vec<u8>,
}

impl ChatTheme {
    /// `ChatTheme::emoji(string &&emoji)`.
    pub fn emoji(mut emoji: Vec<u8>) -> Self {
        if emoji.is_empty() {
            return Self::default();
        }
        Self { type_: ChatThemeType::Emoji, emoji: std::mem::take(&mut emoji) }
    }

    /// `is_default()`.
    pub fn is_default(&self) -> bool {
        self.type_ == ChatThemeType::Default
    }

    /// `is_gift()`: the Gift type is unreachable without a `Td`.
    pub fn is_gift(&self) -> bool {
        false
    }

    /// `add_dependencies`: only a Gift theme adds anything, and a Gift theme
    /// needs a live `Td` to construct -- unreachable here.
    pub fn add_dependencies(&self, _dependencies: &mut Dependencies) {}

    /// `get_chat_theme_object(nullptr)` for the two reachable branches.
    pub fn get_chat_theme_object(&self) -> Option<ChatThemeEmojiObject> {
        match self.type_ {
            ChatThemeType::Default => None,
            ChatThemeType::Emoji => Some(ChatThemeEmojiObject { name: self.emoji.clone() }),
        }
    }

    /// `operator<<`, raw bytes.
    pub fn print_bytes(&self) -> Vec<u8> {
        match self.type_ {
            ChatThemeType::Default => b"default".to_vec(),
            ChatThemeType::Emoji => {
                let mut out = Vec::with_capacity(6 + self.emoji.len());
                out.extend_from_slice(b"emoji ");
                out.extend_from_slice(&self.emoji);
                out
            }
        }
    }
}

/// `td::td_api::chatThemeEmoji`.
pub struct ChatThemeEmojiObject {
    pub name: Vec<u8>,
}

impl ChatThemeEmojiObject {
    pub fn get_id(&self) -> i32 {
        CHAT_THEME_EMOJI_ID
    }
}