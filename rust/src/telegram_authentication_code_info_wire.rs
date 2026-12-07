//! The `SendCodeHelper::AuthenticationCodeInfo` TL wire
//! (`td/telegram/SendCodeHelper.hpp:16-34`): the
//! `AuthenticationCodeInfo::store`/`parse` template pair.
//!
//! Wire: `type` (`Type : int32`, a 12-value enum), `length` (`int32`),
//! `push_timeout` (`int32`), `cloud_project_number` (`int64`), `pattern`
//! (TL string). No flag word and no validation, so the default object is
//! `4 + 4 + 4 + 8 + 4 = 24` bytes.
//!
//! `td::parse(enum)` is a raw `static_cast` (`tl_helpers.h:243-248`) with no
//! range check, so any `int32` type is accepted and re-stored verbatim. Nothing
//! CHECKs.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `AuthenticationCodeInfo::Type` values (`SendCodeHelper.h:66-79`).
pub const TYPE_NONE: i32 = 0;
pub const TYPE_MESSAGE: i32 = 1;
pub const TYPE_SMS: i32 = 2;
pub const TYPE_CALL: i32 = 3;
pub const TYPE_FLASH_CALL: i32 = 4;
pub const TYPE_MISSED_CALL: i32 = 5;
pub const TYPE_FRAGMENT: i32 = 6;
pub const TYPE_FIREBASE_ANDROID_SAFETY_NET: i32 = 7;
pub const TYPE_FIREBASE_IOS: i32 = 8;
pub const TYPE_SMS_WORD: i32 = 9;
pub const TYPE_SMS_PHRASE: i32 = 10;
pub const TYPE_FIREBASE_ANDROID_PLAY_INTEGRITY: i32 = 11;

/// `td::SendCodeHelper::AuthenticationCodeInfo` (`SendCodeHelper.h:80-84`):
/// `type`, `length`, `push_timeout`, `cloud_project_number`, `pattern`.
#[derive(Clone, PartialEq, Eq, Debug, Default)]
pub struct AuthenticationCodeInfoWire {
    /// The raw `Type` wire value; any `int32` is kept verbatim.
    pub type_: i32,
    pub length: i32,
    pub push_timeout: i32,
    pub cloud_project_number: i64,
    pub pattern: Vec<u8>,
}

impl AuthenticationCodeInfoWire {
    /// `AuthenticationCodeInfo::store` (`SendCodeHelper.hpp:16-24`).
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_int(self.type_);
        writer.store_int(self.length);
        writer.store_int(self.push_timeout);
        writer.store_long(self.cloud_project_number);
        writer.store_string(&self.pattern);
    }

    /// `AuthenticationCodeInfo::parse` (`SendCodeHelper.hpp:26-34`): the five
    /// fields in order, no validation.
    pub fn parse(reader: &mut TlReader) -> Self {
        let type_ = reader.fetch_int();
        let length = reader.fetch_int();
        let push_timeout = reader.fetch_int();
        let cloud_project_number = reader.fetch_long();
        let pattern = reader.fetch_string();
        AuthenticationCodeInfoWire { type_, length, push_timeout, cloud_project_number, pattern }
    }
}