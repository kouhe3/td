//! `td/telegram/BusinessGreetingMessage.cpp`: the two constructors,
//! `is_valid`/`is_empty`, `operator==` and `operator<<` (the object builders
//! and the input builder need a live `Td`; `add_dependencies` only touches the
//! private user set of `Dependencies`).
//!
//!   * the wire constructor copies the shortcut and recipients (plain
//!     `businessRecipients`), then clamps `no_activity_days / 7 * 7` into
//!     `[7, 28]` with C++ truncating division (-8 -> -7 -> 7, 35 -> 28);
//!   * the td_api constructor leaves a fully default object for any
//!     `inactivity_days` outside {7,14,21,28}, otherwise copies the shortcut,
//!     recipients (`allow_excluded = false`) and days;
//!   * `is_valid` is `0 < shortcut <= 1999999999`; `is_empty` negates it;
//!   * `print` is `greeting message shortcut <id> <recipients> after <days>
//!     inactivity days`.

#![allow(dead_code)]

use crate::telegram_business_recipients::BusinessRecipients;

pub const MAX_SERVER_SHORTCUT_ID: i32 = 1999999999;

#[derive(Clone, Default, PartialEq, Eq)]
pub struct BusinessGreetingMessage {
    pub shortcut_id: i32,
    pub recipients: BusinessRecipients,
    pub inactivity_days: i32,
}

impl BusinessGreetingMessage {
    pub fn from_wire(
        shortcut_id: i32,
        users: &[i64],
        existing_chats: bool,
        new_chats: bool,
        contacts: bool,
        non_contacts: bool,
        exclude_selected: bool,
        no_activity_days: i32,
    ) -> BusinessGreetingMessage {
        BusinessGreetingMessage {
            shortcut_id,
            recipients: BusinessRecipients::from_wire(
                users,
                existing_chats,
                new_chats,
                contacts,
                non_contacts,
                exclude_selected,
            ),
            // `clamp(no_activity_days / 7 * 7, 7, 28)` with C++ truncating
            // division (Rust `/` on integers truncates toward zero too).
            inactivity_days: (no_activity_days / 7 * 7).clamp(7, 28),
        }
    }

    pub fn from_td(
        shortcut_id: i32,
        chat_ids: &[i64],
        existing_chats: bool,
        new_chats: bool,
        contacts: bool,
        non_contacts: bool,
        exclude_selected: bool,
        inactivity_days: i32,
    ) -> BusinessGreetingMessage {
        if !(7..=28).contains(&inactivity_days) || inactivity_days % 7 != 0 {
            return BusinessGreetingMessage::default();
        }
        BusinessGreetingMessage {
            shortcut_id,
            recipients: BusinessRecipients::from_td(
                chat_ids,
                &[],
                false,
                existing_chats,
                new_chats,
                contacts,
                non_contacts,
                exclude_selected,
            ),
            inactivity_days,
        }
    }

    pub fn is_valid(&self) -> bool {
        self.shortcut_id > 0 && self.shortcut_id <= MAX_SERVER_SHORTCUT_ID
    }

    pub fn is_empty(&self) -> bool {
        !self.is_valid()
    }

    pub fn print(&self) -> String {
        format!(
            "greeting message shortcut {} {} after {} inactivity days",
            self.shortcut_id,
            self.recipients.render(),
            self.inactivity_days
        )
    }
}