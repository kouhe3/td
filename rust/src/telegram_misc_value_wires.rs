//! The three remaining small wires:
//!   * `BusinessGreetingMessage` (`BusinessGreetingMessage.hpp:16-33`): a
//!     zero-bit flag word, a bare int32 `QuickReplyShortcutId`, the judged
//!     `BusinessRecipients` pair and the int32 inactivity days (16 bytes);
//!   * `StarGiftBackground` (`StarGiftBackground.hpp:15-31`): a zero-bit flag
//!     word and three int32 colours (16 bytes);
//!   * `Birthdate` (`Birthdate.hpp:15-23`): one int32 with no validation,
//!     `is_empty()` being `== 0` (4 bytes).
//!
//! None of the three validates its payload, has a CHECK, or has a version
//! branch of its own; `UserId` inside the recipients takes the 8-byte branch,
//! so the probe pins version 61.

#![allow(dead_code)]

use crate::telegram_business_recipients::BusinessRecipients;
use crate::tl_binary::{TlReader, TlWriter};

/// `td::BusinessGreetingMessage` (`BusinessGreetingMessage.h:28-53`).
#[derive(Clone, Default, PartialEq, Eq)]
pub struct BusinessGreetingMessageWire {
    pub shortcut_id: i32,
    pub recipients: BusinessRecipients,
    pub inactivity_days: i32,
}

impl BusinessGreetingMessageWire {
    /// `BusinessGreetingMessage::store` (`BusinessGreetingMessage.hpp:16-25`).
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_uint(0);
        writer.store_int(self.shortcut_id);
        self.recipients.store(writer);
        writer.store_int(self.inactivity_days);
    }

    /// `BusinessGreetingMessage::parse` (`BusinessGreetingMessage.hpp:27-33`):
    /// the zero-bit flag word rejects any set bit at offset 4.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        if flags != 0 {
            reader.set_error();
        }
        let shortcut_id = reader.fetch_int();
        let mut recipients = BusinessRecipients::default();
        recipients.parse(reader);
        let inactivity_days = reader.fetch_int();
        Self { shortcut_id, recipients, inactivity_days }
    }
}

/// `td::StarGiftBackground` (`StarGiftBackground.h:21-47`).
#[derive(Clone, Default, PartialEq, Eq)]
pub struct StarGiftBackgroundWire {
    pub center_color: i32,
    pub edge_color: i32,
    pub text_color: i32,
}

impl StarGiftBackgroundWire {
    /// `StarGiftBackground::store` (`StarGiftBackground.hpp:15-23`).
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_uint(0);
        writer.store_int(self.center_color);
        writer.store_int(self.edge_color);
        writer.store_int(self.text_color);
    }

    /// `StarGiftBackground::parse` (`StarGiftBackground.hpp:25-31`).
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        if flags != 0 {
            reader.set_error();
        }
        Self {
            center_color: reader.fetch_int(),
            edge_color: reader.fetch_int(),
            text_color: reader.fetch_int(),
        }
    }
}

/// `td::Birthdate` (`Birthdate.h:15-46`).
#[derive(Clone, Default, PartialEq, Eq)]
pub struct BirthdateWire {
    pub birthdate: i32,
}

impl BirthdateWire {
    /// `Birthdate::is_empty` (`Birthdate.h:36-38`).
    pub fn is_empty(&self) -> bool {
        self.birthdate == 0
    }

    /// `Birthdate::store` (`Birthdate.hpp:15-19`).
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_int(self.birthdate);
    }

    /// `Birthdate::parse` (`Birthdate.hpp:21-23`): raw int32, no validation.
    pub fn parse(reader: &mut TlReader) -> Self {
        Self { birthdate: reader.fetch_int() }
    }
}
