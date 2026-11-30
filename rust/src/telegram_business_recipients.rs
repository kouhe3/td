//! `td/telegram/BusinessRecipients.cpp`: the wire/bot/td constructors and the
//! two value methods. Extracted from `bin/business_recipients_probe.rs` when
//! `BusinessConnectedBot` needed the same model; the lane's narration is
//! unchanged.
//!
//!   * the wire constructor keeps `0 < id <= 2^40 - 1` only, in wire order,
//!     duplicates included (`UserId::get_user_ids(users_, true)`);
//!   * the bot constructor additionally keeps `exclude_users_`;
//!   * the `td_api` constructor keeps dialog ids of `DialogType::User` only and
//!     reads the excluded list only when `allow_excluded`, appending it to the
//!     tail of `user_ids` and clearing it when `exclude_selected` is set;
//!   * `render` is `operator<<` verbatim: `received by [all private chats
//!     except ]{user N, ...}` plus one `, <clause> ` per set switch in the
//!     order contacts, non-contacts, existing chats, new chats, with
//!     `excluded_user_ids` never printed;
//!   * `==` compares all seven members, `excluded_user_ids` included.

#![allow(dead_code)]

use crate::telegram_dialog_id::{DialogId, DialogType, MAX_USER_ID};
use crate::telegram_dependencies::Dependencies;

/// `UserId::is_valid()`: `0 < id <= (1 << 40) - 1`.
pub fn user_id_is_valid(id: i64) -> bool {
    0 < id && id <= MAX_USER_ID
}

/// `UserId::get_user_ids(ids, true)`, spelled out: filter only, no dedupe and
/// no sorting.
pub fn valid_user_ids(ids: &[i64]) -> Vec<i64> {
    ids.iter().copied().filter(|id| user_id_is_valid(*id)).collect()
}

#[derive(Clone, Default, PartialEq, Eq)]
pub struct BusinessRecipients {
    pub user_ids: Vec<i64>,
    pub excluded_user_ids: Vec<i64>,
    pub existing_chats: bool,
    pub new_chats: bool,
    pub contacts: bool,
    pub non_contacts: bool,
    pub exclude_selected: bool,
}

impl BusinessRecipients {
    /// `add_dependencies`: `user_ids_` then `excluded_user_ids_`, both through
    /// `Dependencies::add`, which filters invalid ids and dedupes.
    pub fn add_dependencies(&self, dependencies: &mut Dependencies) {
        for &id in &self.user_ids {
            dependencies.add_user_id(id);
        }
        for &id in &self.excluded_user_ids {
            dependencies.add_user_id(id);
        }
    }

    pub fn from_wire(
        users: &[i64],
        existing_chats: bool,
        new_chats: bool,
        contacts: bool,
        non_contacts: bool,
        exclude_selected: bool,
    ) -> BusinessRecipients {
        BusinessRecipients {
            user_ids: valid_user_ids(users),
            excluded_user_ids: Vec::new(),
            existing_chats,
            new_chats,
            contacts,
            non_contacts,
            exclude_selected,
        }
    }

    pub fn from_bot(
        users: &[i64],
        exclude_users: &[i64],
        existing_chats: bool,
        new_chats: bool,
        contacts: bool,
        non_contacts: bool,
        exclude_selected: bool,
    ) -> BusinessRecipients {
        BusinessRecipients {
            user_ids: valid_user_ids(users),
            excluded_user_ids: valid_user_ids(exclude_users),
            existing_chats,
            new_chats,
            contacts,
            non_contacts,
            exclude_selected,
        }
    }

    pub fn from_td(
        chat_ids: &[i64],
        excluded_chat_ids: &[i64],
        allow_excluded: bool,
        existing_chats: bool,
        new_chats: bool,
        contacts: bool,
        non_contacts: bool,
        exclude_selected: bool,
    ) -> BusinessRecipients {
        let mut user_ids = Vec::new();
        for chat_id in chat_ids {
            let dialog = DialogId::from_int64(*chat_id);
            if dialog.get_type() == DialogType::User {
                user_ids.push(dialog.get_user_id());
            }
        }
        let mut excluded_user_ids = Vec::new();
        if allow_excluded {
            for chat_id in excluded_chat_ids {
                let dialog = DialogId::from_int64(*chat_id);
                if dialog.get_type() == DialogType::User {
                    excluded_user_ids.push(dialog.get_user_id());
                }
            }
            if exclude_selected {
                user_ids.append(&mut excluded_user_ids);
            }
        }
        BusinessRecipients {
            user_ids,
            excluded_user_ids,
            existing_chats,
            new_chats,
            contacts,
            non_contacts,
            exclude_selected,
        }
    }

    /// `operator<<` verbatim, spaces included.
    pub fn render(&self) -> String {
        let mut out = String::from("received by ");
        if self.exclude_selected {
            out.push_str("all private chats except ");
        }
        out.push('{');
        for (index, user_id) in self.user_ids.iter().enumerate() {
            if index > 0 {
                out.push_str(", ");
            }
            out.push_str("user ");
            out.push_str(&user_id.to_string());
        }
        out.push('}');
        if self.contacts {
            out.push_str(", contacts ");
        }
        if self.non_contacts {
            out.push_str(", non-contacts ");
        }
        if self.existing_chats {
            out.push_str(", existing chats ");
        }
        if self.new_chats {
            out.push_str(", new chats ");
        }
        out
    }
}
