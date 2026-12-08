//! The `NotificationGroupInfo` TL wire
//! (`td/telegram/NotificationGroupInfo.hpp:14-34`): the `store`/`parse`
//! template pair.
//!
//! No flag word: `group_id_` (`NotificationGroupId`, int32),
//! `last_notification_date_` (int32), `last_notification_id_`
//! (`NotificationId`, int32), `max_removed_notification_id_`
//! (`NotificationId`, int32), then `max_removed_object_id_`
//! (`NotificationObjectId`, int64).
//!
//! `store` writes all five unconditionally (24 bytes). `parse` reads the
//! int64 only when `version >= Version::AddNotificationGroupInfoMaxRemovedMessageId`
//! (19), so a version-18 stream is 16 bytes; trailing object-id bytes then trip
//! `fetch_end`. `is_key_changed_` / `try_reuse_` are runtime flags, never
//! stored. Nothing CHECKs.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `Version::AddNotificationGroupInfoMaxRemovedMessageId`
/// (`td/telegram/Version.h:35`, enum ordinal 19).
pub const ADD_NOTIFICATION_GROUP_INFO_MAX_REMOVED_MESSAGE_ID: i32 = 19;

/// `td::NotificationGroupInfo` (`NotificationGroupInfo.h:18-26`), wire fields
/// only.
#[derive(Clone, Copy, PartialEq, Eq, Debug, Default)]
pub struct NotificationGroupInfoWire {
    pub group_id: i32,
    pub last_notification_date: i32,
    pub last_notification_id: i32,
    pub max_removed_notification_id: i32,
    pub max_removed_object_id: i64,
}

impl NotificationGroupInfoWire {
    /// `NotificationGroupInfo::store` (`NotificationGroupInfo.hpp:14-22`): all
    /// five fields, version-independent.
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_int(self.group_id);
        writer.store_int(self.last_notification_date);
        writer.store_int(self.last_notification_id);
        writer.store_int(self.max_removed_notification_id);
        writer.store_long(self.max_removed_object_id);
    }

    /// `NotificationGroupInfo::parse` (`NotificationGroupInfo.hpp:24-34`): the
    /// first four fields, then the int64 only when the version is new enough.
    pub fn parse(reader: &mut TlReader, version: i32) -> Self {
        let group_id = reader.fetch_int();
        let last_notification_date = reader.fetch_int();
        let last_notification_id = reader.fetch_int();
        let max_removed_notification_id = reader.fetch_int();
        let max_removed_object_id = if version >= ADD_NOTIFICATION_GROUP_INFO_MAX_REMOVED_MESSAGE_ID {
            reader.fetch_long()
        } else {
            0
        };
        NotificationGroupInfoWire {
            group_id,
            last_notification_date,
            last_notification_id,
            max_removed_notification_id,
            max_removed_object_id,
        }
    }
}