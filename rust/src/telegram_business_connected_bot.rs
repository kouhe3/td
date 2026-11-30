//! `td/telegram/BusinessConnectedBot.cpp`: the two constructors, `is_valid`,
//! `operator==` and `operator<<` (the object builders need a live `Td` and are
//! out of scope).
//!
//!   * the wire constructor `CHECK`s the pointer, copies the bot id verbatim
//!     (`UserId` without validation), builds the recipients through the
//!     `businessBotRecipients` overload and the rights through the wire
//!     overload, and copies `device`, `location`, `date`;
//!   * the td_api constructor maps dialog ids through `BusinessRecipients`
//!     with `allow_excluded = true` and leaves device/location/date defaults;
//!   * `is_valid` is `0 < user_id <= 2^40 - 1`;
//!   * `print` is `connected bot user <id> <recipients> with <rights>` -- the
//!     device, location and date are NOT printed, while `==` compares all six
//!     fields, so two bots can be unequal and print the same text.

#![allow(dead_code)]

use crate::telegram_business_bot_rights::BusinessBotRights;
use crate::telegram_business_recipients::{user_id_is_valid, BusinessRecipients};

#[derive(Clone, Default, PartialEq, Eq)]
pub struct BusinessConnectedBot {
    pub user_id: i64,
    pub recipients: BusinessRecipients,
    pub rights: BusinessBotRights,
    pub device: Vec<u8>,
    pub location: Vec<u8>,
    pub date: i32,
}

impl BusinessConnectedBot {
    pub fn from_wire(
        bot_id: i64,
        users: &[i64],
        exclude_users: &[i64],
        existing_chats: bool,
        new_chats: bool,
        contacts: bool,
        non_contacts: bool,
        exclude_selected: bool,
        rights_flags: [bool; 14],
        device: Vec<u8>,
        location: Vec<u8>,
        date: i32,
    ) -> BusinessConnectedBot {
        BusinessConnectedBot {
            user_id: bot_id,
            recipients: BusinessRecipients::from_bot(
                users,
                exclude_users,
                existing_chats,
                new_chats,
                contacts,
                non_contacts,
                exclude_selected,
            ),
            rights: BusinessBotRights::from_wire(rights_flags),
            device,
            location,
            date,
        }
    }

    pub fn from_td(
        bot_id: i64,
        chat_ids: &[i64],
        excluded_chat_ids: &[i64],
        existing_chats: bool,
        new_chats: bool,
        contacts: bool,
        non_contacts: bool,
        exclude_selected: bool,
        rights_flags: [bool; 14],
    ) -> BusinessConnectedBot {
        BusinessConnectedBot {
            user_id: bot_id,
            recipients: BusinessRecipients::from_td(
                chat_ids,
                excluded_chat_ids,
                true,
                existing_chats,
                new_chats,
                contacts,
                non_contacts,
                exclude_selected,
            ),
            rights: BusinessBotRights::from_td(rights_flags),
            device: Vec::new(),
            location: Vec::new(),
            date: 0,
        }
    }

    pub fn is_valid(&self) -> bool {
        user_id_is_valid(self.user_id)
    }

    pub fn print(&self) -> String {
        format!(
            "connected bot user {} {} with {}",
            self.user_id,
            self.recipients.render(),
            self.rights.print()
        )
    }
}