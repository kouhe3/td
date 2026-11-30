//! `td/telegram/BusinessBotRights.cpp`: a 14-bool value type.
//!
//! Both constructors copy the booleans **positionally** -- the only
//! difference is the wire name (`delete_received_messages_`) versus the td_api
//! name (`can_delete_all_messages_`) at index 3 -- and both null pointers leave
//! every flag false. `legacy(can_reply)` sets only `can_reply`. The two object
//! builders put the 14 flags back in the same order (the wire builder always
//! writes `flags_ = 0`), `==` is the 14-way conjunction, and `operator<<` is
//! `BusinessBotRights` followed by `(name)` for each set flag in declaration
//! order and a bare `]` that has no opening bracket.

#![allow(dead_code)]

pub const TD_BUSINESS_BOT_RIGHTS_ID: i32 = 1224839038;
pub const INPUT_BUSINESS_BOT_RIGHTS_ID: i32 = -1604170505;

pub const PRINT_NAMES: [&str; 14] = [
    "reply",
    "read_messages",
    "delete_sent_messages",
    "delete_received_messages",
    "edit_name",
    "edit_bio",
    "edit_profile_photo",
    "edit_username",
    "view_gifts",
    "sell_gifts",
    "change_gift_settings",
    "transfer_and_upgrade_gifts",
    "transfer_stars",
    "manage_stories",
];

#[derive(Clone, Copy, Default)]
pub struct BusinessBotRights {
    pub flags: [bool; 14],
}

impl BusinessBotRights {
    /// `BusinessBotRights(const object_ptr<telegram_api::businessBotRights>&)`.
    pub fn from_wire(flags: [bool; 14]) -> BusinessBotRights {
        BusinessBotRights { flags }
    }

    /// `BusinessBotRights(const object_ptr<td_api::businessBotRights>&)`.
    pub fn from_td(flags: [bool; 14]) -> BusinessBotRights {
        BusinessBotRights { flags }
    }

    pub fn legacy(can_reply: bool) -> BusinessBotRights {
        let mut flags = [false; 14];
        flags[0] = can_reply;
        BusinessBotRights { flags }
    }

    /// `get_business_bot_rights_object()`: class id + the 14 flags.
    pub fn td_object(&self) -> (i32, [bool; 14]) {
        (TD_BUSINESS_BOT_RIGHTS_ID, self.flags)
    }

    /// `get_input_business_bot_rights()`: class id, `flags_` (always 0) and the
    /// 14 flags in wire order (positionally the same).
    pub fn input_object(&self) -> (i32, i32, [bool; 14]) {
        (INPUT_BUSINESS_BOT_RIGHTS_ID, 0, self.flags)
    }

    pub fn print(&self) -> String {
        let mut out = String::from("BusinessBotRights");
        for (flag, name) in self.flags.iter().zip(PRINT_NAMES.iter()) {
            if *flag {
                out.push('(');
                out.push_str(name);
                out.push(')');
            }
        }
        out.push(']');
        out
    }

    pub fn flags_string(&self) -> String {
        self.flags
            .iter()
            .map(|flag| if *flag { '1' } else { '0' })
            .collect()
    }
}

impl PartialEq for BusinessBotRights {
    fn eq(&self, other: &BusinessBotRights) -> bool {
        self.flags == other.flags
    }
}

impl Eq for BusinessBotRights {}