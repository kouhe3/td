//! `td/telegram/EmojiGroup.cpp`: the three-branch `EmojiGroup` constructor and
//! `EmojiGroupList`'s constructor, `is_expired`, `update_next_reload_time` and
//! `get_icon_custom_emoji_ids`. Both `get_*_object(StickersManager *)` calls
//! need `get_custom_emoji_sticker_object`, and `StickersManager` is a
//! `final : Actor` -- blocked.
//!
//!   * all three branches copy the title and the icon id; `group`/`greeting`
//!     also move the emoticons into `emojis_`, `premium` leaves it empty, and
//!     only `greeting`/`premium` set their flag;
//!   * the list keeps the language codes and hash, transforms the groups in
//!     order, and sets `next_reload_time = now + 3600`;
//!   * `is_expired` is `next_reload_time < now`, so a default list (0.0) is
//!     expired and a fresh one is not;
//!   * `update_next_reload_time` resets the same +3600 window;
//!   * `get_icon_custom_emoji_ids` walks the groups in order.

#![allow(dead_code)]

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum EmojiGroupKind {
    Group,
    Greeting,
    Premium,
}

#[derive(Clone, Default, PartialEq, Eq, Debug)]
pub struct EmojiGroup {
    pub title: Vec<u8>,
    pub icon_custom_emoji_id: i64,
    pub emojis: Vec<Vec<u8>>,
    pub is_greeting: bool,
    pub is_premium: bool,
}

impl EmojiGroup {
    /// The wire constructor; `premium` never carries emoticons.
    pub fn from_wire(kind: EmojiGroupKind, title: Vec<u8>, icon: i64, emojis: Vec<Vec<u8>>) -> Self {
        match kind {
            EmojiGroupKind::Group => Self { title, icon_custom_emoji_id: icon, emojis, is_greeting: false, is_premium: false },
            EmojiGroupKind::Greeting => {
                Self { title, icon_custom_emoji_id: icon, emojis, is_greeting: true, is_premium: false }
            }
            EmojiGroupKind::Premium => Self {
                title,
                icon_custom_emoji_id: icon,
                emojis: Vec::new(),
                is_greeting: false,
                is_premium: true,
            },
        }
    }

    pub fn get_icon_custom_emoji_id(&self) -> i64 {
        self.icon_custom_emoji_id
    }
}

#[derive(Clone, Default)]
pub struct EmojiGroupList {
    pub used_language_codes: Vec<u8>,
    pub hash: i32,
    pub emoji_groups: Vec<EmojiGroup>,
    pub next_reload_time: f64,
}

impl EmojiGroupList {
    /// The constructor's `next_reload_time_ = Time::now() + 3600`, with `now`
    /// passed in.
    pub fn new(used_language_codes: Vec<u8>, hash: i32, emoji_groups: Vec<EmojiGroup>, now: f64) -> Self {
        Self { used_language_codes, hash, emoji_groups, next_reload_time: now + 3600.0 }
    }

    /// `is_expired()`.
    pub fn is_expired(&self, now: f64) -> bool {
        self.next_reload_time < now
    }

    /// `update_next_reload_time()`.
    pub fn update_next_reload_time(&mut self, now: f64) {
        self.next_reload_time = now + 3600.0;
    }

    /// `get_icon_custom_emoji_ids()`.
    pub fn get_icon_custom_emoji_ids(&self) -> Vec<i64> {
        self.emoji_groups.iter().map(EmojiGroup::get_icon_custom_emoji_id).collect()
    }

    /// `|next_reload_time - now - 3600| < 0.5`: the absolute wall-clock value
    /// is not reproducible, only the +3600 window is.
    pub fn delta_ok(&self, now: f64) -> bool {
        (self.next_reload_time - now - 3600.0).abs() < 0.5
    }
}

/// `td::Time::now()`; both sides compare their own clock against their own
/// `next_reload_time`, so the epoch does not need to match across the two.
pub fn now() -> f64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .expect("clock before the epoch")
        .as_secs_f64()
}