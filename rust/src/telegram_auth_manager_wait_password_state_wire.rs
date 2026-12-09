//! The `AuthManager::WaitPasswordState` TL wire
//! (`td/telegram/AuthManager.hpp:15-43`): the `store`/`parse` template pair.
//!
//! **No flag word.** Ten fields in order: the TL strings
//! `current_client_salt_`, `current_server_salt_`, the int32 `srp_g_`, the
//! strings `srp_p_` and `srp_B_`, the int64 `srp_id_`, the string `hint_`, the
//! int32-shaped bool `has_recovery_`, the string `email_address_pattern_` and
//! the int32-shaped bool `has_secure_values_`.
//!
//! The default object is 44 bytes: six empty string headers, the int32, the
//! int64 and the two booleans. `store(bool)` writes an int32 0/1 and
//! `parse(bool)` reads `fetch_int() != 0`, so a non-canonical int32 normalizes
//! to 1 on restore. Nothing validates, nothing CHECKs and there is no version
//! branch.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td::AuthManager::WaitPasswordState` (`AuthManager.h:144-158`).
#[derive(Clone, Default, PartialEq, Eq, Debug)]
pub struct WaitPasswordStateWire {
    pub current_client_salt: Vec<u8>,
    pub current_server_salt: Vec<u8>,
    pub srp_g: i32,
    pub srp_p: Vec<u8>,
    pub srp_b: Vec<u8>,
    pub srp_id: i64,
    pub hint: Vec<u8>,
    pub has_recovery: bool,
    pub email_address_pattern: Vec<u8>,
    pub has_secure_values: bool,
}

impl WaitPasswordStateWire {
    /// `WaitPasswordState::store` (`AuthManager.hpp:15-28`): the ten fields in
    /// order, with the booleans stored as int32 0/1.
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_string(&self.current_client_salt);
        writer.store_string(&self.current_server_salt);
        writer.store_int(self.srp_g);
        writer.store_string(&self.srp_p);
        writer.store_string(&self.srp_b);
        writer.store_long(self.srp_id);
        writer.store_string(&self.hint);
        writer.store_int(self.has_recovery as i32);
        writer.store_string(&self.email_address_pattern);
        writer.store_int(self.has_secure_values as i32);
    }

    /// `WaitPasswordState::parse` (`AuthManager.hpp:30-43`): the same ten
    /// fields; the booleans are `fetch_int() != 0`. Nothing validates.
    pub fn parse(reader: &mut TlReader) -> Self {
        let current_client_salt = reader.fetch_string();
        let current_server_salt = reader.fetch_string();
        let srp_g = reader.fetch_int();
        let srp_p = reader.fetch_string();
        let srp_b = reader.fetch_string();
        let srp_id = reader.fetch_long();
        let hint = reader.fetch_string();
        let has_recovery = reader.fetch_int() != 0;
        let email_address_pattern = reader.fetch_string();
        let has_secure_values = reader.fetch_int() != 0;
        WaitPasswordStateWire {
            current_client_salt,
            current_server_salt,
            srp_g,
            srp_p,
            srp_b,
            srp_id,
            hint,
            has_recovery,
            email_address_pattern,
            has_secure_values,
        }
    }
}