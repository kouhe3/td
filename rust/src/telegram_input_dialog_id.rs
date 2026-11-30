//! `td/telegram/InputDialogId.cpp`: the (DialogId, access_hash) pair and its
//! conversions to/from wire `InputPeer` objects.
//!
//! Facts this module reproduces:
//!   * the constructor accepts `inputPeerUser` / `inputPeerChat` /
//!     `inputPeerChannel` only when their id is valid for the type; user and
//!     channel also carry the access hash, chat leaves it 0; every other class
//!     (empty, self, the FromMessage classes) and every invalid id leaves the
//!     default invalid value;
//!   * `get_input_peer()` builds the three wire classes back and returns `None`
//!     for a secret chat or an invalid dialog (`None` type);
//!   * `get_input_dialog_ids` skips invalid peers and keeps the FIRST peer per
//!     dialog id (later duplicates, hash included, are dropped); the optional
//!     `added` set can block an id outright; the order is input order;
//!   * `are_equivalent` skips secret chats on both sides at each step and then
//!     compares the remaining dialog ids pairwise; both sides must run out
//!     together, so trailing secret chats are ignored;
//!   * `contains` is any-member equality, `remove` drops EVERY match, keeps the
//!     order and returns whether anything was removed.

#![allow(dead_code)]

use std::collections::HashSet;

use crate::telegram_dialog_id::{
    DialogId, DialogType, MAX_CHANNEL_ID, MAX_CHAT_ID, MAX_MONOFORUM_CHANNEL_ID, MAX_USER_ID,
    MIN_MONOFORUM_CHANNEL_ID,
};

pub const INPUT_PEER_USER_ID: i32 = -571955892;
pub const INPUT_PEER_CHAT_ID: i32 = 900291769;
pub const INPUT_PEER_CHANNEL_ID: i32 = 666680316;
pub const INPUT_PEER_EMPTY_ID: i32 = 2134579434;
pub const INPUT_PEER_SELF_ID: i32 = 2107670217;
pub const INPUT_DIALOG_PEER_ID: i32 = -55902537;

#[derive(Clone)]
pub enum InputPeer {
    User { user_id: i64, access_hash: i64 },
    Chat { chat_id: i64 },
    Channel { channel_id: i64, access_hash: i64 },
    Empty,
    SelfPeer,
}

impl InputPeer {
    pub fn class_id(&self) -> i32 {
        match self {
            InputPeer::User { .. } => INPUT_PEER_USER_ID,
            InputPeer::Chat { .. } => INPUT_PEER_CHAT_ID,
            InputPeer::Channel { .. } => INPUT_PEER_CHANNEL_ID,
            InputPeer::Empty => INPUT_PEER_EMPTY_ID,
            InputPeer::SelfPeer => INPUT_PEER_SELF_ID,
        }
    }

    /// The probe's rendering: class id and the fields of that class.
    pub fn render(&self) -> String {
        match self {
            InputPeer::User {
                user_id,
                access_hash,
            } => format!("id={} u={} h={}", self.class_id(), user_id, access_hash),
            InputPeer::Chat { chat_id } => format!("id={} c={}", self.class_id(), chat_id),
            InputPeer::Channel {
                channel_id,
                access_hash,
            } => format!("id={} h={} a={}", self.class_id(), channel_id, access_hash),
            InputPeer::Empty | InputPeer::SelfPeer => format!("id={}", self.class_id()),
        }
    }
}

fn is_valid_user_id(id: i64) -> bool {
    0 < id && id <= MAX_USER_ID
}

fn is_valid_chat_id(id: i64) -> bool {
    0 < id && id <= MAX_CHAT_ID
}

fn is_valid_channel_id(id: i64) -> bool {
    let is_regular = 0 < id && id < MAX_CHANNEL_ID;
    let is_monoforum = MIN_MONOFORUM_CHANNEL_ID <= id && id < MAX_MONOFORUM_CHANNEL_ID;
    is_regular || is_monoforum
}

#[derive(Clone, Copy, Default)]
pub struct InputDialogId {
    pub dialog_id: DialogId,
    pub access_hash: i64,
}

impl InputDialogId {
    pub fn from_dialog(dialog_id: DialogId) -> InputDialogId {
        InputDialogId {
            dialog_id,
            access_hash: 0,
        }
    }

    /// `InputDialogId(const tl_object_ptr<InputPeer>&)`: the peer is not null on
    /// this path (a null one is `CHECK`ed, i.e. an abort case in the harness).
    pub fn from_peer(peer: &InputPeer) -> InputDialogId {
        match peer {
            InputPeer::User {
                user_id,
                access_hash,
            } => {
                if is_valid_user_id(*user_id) {
                    InputDialogId {
                        dialog_id: DialogId::from_user(*user_id),
                        access_hash: *access_hash,
                    }
                } else {
                    InputDialogId::default()
                }
            }
            InputPeer::Chat { chat_id } => {
                if is_valid_chat_id(*chat_id) {
                    InputDialogId {
                        dialog_id: DialogId::from_chat(*chat_id),
                        access_hash: 0,
                    }
                } else {
                    InputDialogId::default()
                }
            }
            InputPeer::Channel {
                channel_id,
                access_hash,
            } => {
                if is_valid_channel_id(*channel_id) {
                    InputDialogId {
                        dialog_id: DialogId::from_channel(*channel_id),
                        access_hash: *access_hash,
                    }
                } else {
                    InputDialogId::default()
                }
            }
            InputPeer::Empty | InputPeer::SelfPeer => InputDialogId::default(),
        }
    }

    pub fn is_valid(&self) -> bool {
        self.dialog_id.is_valid()
    }

    pub fn get_dialog_id(&self) -> DialogId {
        self.dialog_id
    }

    /// `get_input_peer()`: `None` for secret chats and invalid dialogs.
    pub fn get_input_peer(&self) -> Option<InputPeer> {
        let dialog_id = self.dialog_id;
        match dialog_id.get_type() {
            DialogType::User => Some(InputPeer::User {
                user_id: dialog_id.get_user_id(),
                access_hash: self.access_hash,
            }),
            DialogType::Chat => Some(InputPeer::Chat {
                chat_id: dialog_id.get_chat_id(),
            }),
            DialogType::Channel => Some(InputPeer::Channel {
                channel_id: dialog_id.get_channel_id(),
                access_hash: self.access_hash,
            }),
            DialogType::SecretChat | DialogType::None => None,
        }
    }

    pub fn get_input_dialog_ids(
        peers: &[InputPeer],
        added: &mut HashSet<i64>,
    ) -> Vec<InputDialogId> {
        let mut result = Vec::with_capacity(peers.len());
        for peer in peers {
            let input_dialog_id = InputDialogId::from_peer(peer);
            if input_dialog_id.is_valid() && added.insert(input_dialog_id.get_dialog_id().id) {
                result.push(input_dialog_id);
            }
        }
        result
    }

    pub fn get_dialog_ids(input_dialog_ids: &[InputDialogId]) -> Vec<DialogId> {
        input_dialog_ids
            .iter()
            .map(|input_dialog_id| input_dialog_id.get_dialog_id())
            .collect()
    }

    /// `get_input_peers`: `CHECK(input_peer != nullptr)` per element, so a
    /// secret or invalid element aborts (an abort case in the harness).
    pub fn get_input_peers(input_dialog_ids: &[InputDialogId]) -> Vec<InputPeer> {
        let mut result = Vec::with_capacity(input_dialog_ids.len());
        for input_dialog_id in input_dialog_ids {
            match input_dialog_id.get_input_peer() {
                Some(peer) => result.push(peer),
                None => std::process::abort(),
            }
        }
        result
    }

    /// `get_input_dialog_peers`: null peers are silently skipped.
    pub fn get_input_dialog_peers(input_dialog_ids: &[InputDialogId]) -> Vec<InputPeer> {
        let mut result = Vec::with_capacity(input_dialog_ids.len());
        for input_dialog_id in input_dialog_ids {
            if let Some(peer) = input_dialog_id.get_input_peer() {
                result.push(peer);
            }
        }
        result
    }

    /// `are_equivalent`: secret chats are skipped on both sides, then the rest
    /// must match pairwise, and both iterators must end together.
    pub fn are_equivalent(lhs: &[InputDialogId], rhs: &[InputDialogId]) -> bool {
        let mut lhs_index = 0;
        let mut rhs_index = 0;
        loop {
            while lhs_index < lhs.len()
                && lhs[lhs_index].get_dialog_id().get_type() == DialogType::SecretChat
            {
                lhs_index += 1;
            }
            while rhs_index < rhs.len()
                && rhs[rhs_index].get_dialog_id().get_type() == DialogType::SecretChat
            {
                rhs_index += 1;
            }
            if lhs_index == lhs.len() || rhs_index == rhs.len() {
                break;
            }
            if lhs[lhs_index].get_dialog_id() != rhs[rhs_index].get_dialog_id() {
                return false;
            }
            lhs_index += 1;
            rhs_index += 1;
        }
        lhs_index == lhs.len() && rhs_index == rhs.len()
    }

    pub fn contains(input_dialog_ids: &[InputDialogId], dialog_id: DialogId) -> bool {
        input_dialog_ids
            .iter()
            .any(|input_dialog_id| input_dialog_id.get_dialog_id() == dialog_id)
    }

    /// `td::remove_if`: drop every match, keep the order, report whether any
    /// element was removed.
    pub fn remove(input_dialog_ids: &mut Vec<InputDialogId>, dialog_id: DialogId) -> bool {
        let before = input_dialog_ids.len();
        input_dialog_ids.retain(|input_dialog_id| input_dialog_id.get_dialog_id() != dialog_id);
        input_dialog_ids.len() != before
    }
}

impl PartialEq for InputDialogId {
    fn eq(&self, other: &InputDialogId) -> bool {
        self.dialog_id == other.dialog_id && self.access_hash == other.access_hash
    }
}

impl Eq for InputDialogId {}