//! `td/telegram/DialogFilter.hpp:16-108`: the `store`/`parse` templates.
//!
//! Wire: a `uint32` of sixteen flags (`STORE_FLAG` order), the filter id
//! (`int32`), the title text (string), the title entities
//! (`vector<MessageEntity>`, bit 14), the emoji (string), the three
//! `vector<InputDialogId>` groups (bits 8/9/10) and the color id (`int32`,
//! bit 13). `parse` runs `keep_only_custom_emoji(title_)` after the entities,
//! so every other entity kind is dropped there even though it was read.
//!
//! `InputDialogId` is `dialog_id` (`int64`) plus `access_hash` (`int64`);
//! `MessageEntity` is `type`/`offset`/`length` plus a type-dependent payload
//! (`PreCode`/`TextUrl` a string, `MentionName`/`CustomEmoji` an `int64`,
//! `MediaTimestamp` an `int32`, `FormattedDate` two `int32`s).

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

pub const ENTITY_PRE_CODE: i32 = 9;
pub const ENTITY_TEXT_URL: i32 = 10;
pub const ENTITY_MENTION_NAME: i32 = 11;
pub const ENTITY_MEDIA_TIMESTAMP: i32 = 18;
pub const ENTITY_CUSTOM_EMOJI: i32 = 20;
pub const ENTITY_FORMATTED_DATE: i32 = 22;

/// `td/telegram/InputDialogId.h:65-75`.
#[derive(Clone, Default)]
pub struct InputDialogId {
    pub dialog_id: i64,
    pub access_hash: i64,
}

impl InputDialogId {
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_long(self.dialog_id);
        writer.store_long(self.access_hash);
    }

    pub fn parse(reader: &mut TlReader) -> InputDialogId {
        InputDialogId { dialog_id: reader.fetch_long(), access_hash: reader.fetch_long() }
    }
}

/// `td/telegram/MessageEntity.hpp:15-62`, all nine payload shapes.
#[derive(Clone, Default)]
pub struct Entity {
    pub type_: i32,
    pub offset: i32,
    pub length: i32,
    pub argument: Vec<u8>,
    pub user_id: i64,
    pub media_timestamp: i32,
    pub custom_emoji_id: i64,
    pub date: i32,
    pub date_flags: i32,
}

impl Entity {
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_int(self.type_);
        writer.store_int(self.offset);
        writer.store_int(self.length);
        if self.type_ == ENTITY_PRE_CODE || self.type_ == ENTITY_TEXT_URL {
            writer.store_string(&self.argument);
        }
        if self.type_ == ENTITY_MENTION_NAME {
            writer.store_long(self.user_id);
        }
        if self.type_ == ENTITY_MEDIA_TIMESTAMP {
            writer.store_int(self.media_timestamp);
        }
        if self.type_ == ENTITY_CUSTOM_EMOJI {
            writer.store_long(self.custom_emoji_id);
        }
        if self.type_ == ENTITY_FORMATTED_DATE {
            writer.store_int(self.date);
            writer.store_int(self.date_flags);
        }
    }

    pub fn parse(reader: &mut TlReader) -> Entity {
        let mut entity = Entity {
            type_: reader.fetch_int(),
            offset: reader.fetch_int(),
            length: reader.fetch_int(),
            ..Default::default()
        };
        if entity.type_ == ENTITY_PRE_CODE || entity.type_ == ENTITY_TEXT_URL {
            entity.argument = reader.fetch_string();
        }
        if entity.type_ == ENTITY_MENTION_NAME {
            entity.user_id = reader.fetch_long();
        }
        if entity.type_ == ENTITY_MEDIA_TIMESTAMP {
            entity.media_timestamp = reader.fetch_int();
        }
        if entity.type_ == ENTITY_CUSTOM_EMOJI {
            entity.custom_emoji_id = reader.fetch_long();
        }
        if entity.type_ == ENTITY_FORMATTED_DATE {
            entity.date = reader.fetch_int();
            entity.date_flags = reader.fetch_int();
        }
        entity
    }
}

/// `td/telegram/DialogFilter.h:124-147` plus the eleven direct bools.
#[derive(Clone, Default)]
pub struct DialogFilter {
    pub dialog_filter_id: i32,
    pub title_text: Vec<u8>,
    pub title_entities: Vec<Entity>,
    pub emoji: Vec<u8>,
    pub pinned_dialog_ids: Vec<InputDialogId>,
    pub included_dialog_ids: Vec<InputDialogId>,
    pub excluded_dialog_ids: Vec<InputDialogId>,
    pub color_id: i32,
    pub exclude_muted: bool,
    pub exclude_read: bool,
    pub exclude_archived: bool,
    pub include_contacts: bool,
    pub include_non_contacts: bool,
    pub include_bots: bool,
    pub include_groups: bool,
    pub include_channels: bool,
    pub is_shareable: bool,
    pub has_my_invites: bool,
    pub animate_title: bool,
}

impl DialogFilter {
    /// The empty filter: `color_id_` defaults to -1 (meaning `has_color_id` is
    /// false), everything else is zero.
    pub fn new() -> DialogFilter {
        DialogFilter { color_id: -1, ..Default::default() }
    }

    pub fn store(&self, writer: &mut TlWriter) {
        let has_pinned = !self.pinned_dialog_ids.is_empty();
        let has_included = !self.included_dialog_ids.is_empty();
        let has_excluded = !self.excluded_dialog_ids.is_empty();
        let has_color_id = self.color_id != -1;
        let has_title_entities = !self.title_entities.is_empty();
        let bools = [
            self.exclude_muted,
            self.exclude_read,
            self.exclude_archived,
            self.include_contacts,
            self.include_non_contacts,
            self.include_bots,
            self.include_groups,
            self.include_channels,
            has_pinned,
            has_included,
            has_excluded,
            self.is_shareable,
            self.has_my_invites,
            has_color_id,
            has_title_entities,
            self.animate_title,
        ];
        let mut flags: u32 = 0;
        for (index, flag) in bools.iter().enumerate() {
            if *flag {
                flags |= 1 << index;
            }
        }
        writer.store_uint(flags);
        writer.store_int(self.dialog_filter_id);
        writer.store_string(&self.title_text);
        if has_title_entities {
            store_entities(&self.title_entities, writer);
        }
        writer.store_string(&self.emoji);
        if has_pinned {
            store_input_dialog_ids(&self.pinned_dialog_ids, writer);
        }
        if has_included {
            store_input_dialog_ids(&self.included_dialog_ids, writer);
        }
        if has_excluded {
            store_input_dialog_ids(&self.excluded_dialog_ids, writer);
        }
        if has_color_id {
            writer.store_int(self.color_id);
        }
    }

    pub fn parse(reader: &mut TlReader) -> DialogFilter {
        let flags = reader.fetch_uint();
        // `color_id_` starts at -1 (the default object), otherwise a re-store
        // would set `has_color_id` for a wire that never carried it.
        let mut filter = DialogFilter {
            exclude_muted: flags & 1 != 0,
            exclude_read: flags & 2 != 0,
            exclude_archived: flags & 4 != 0,
            include_contacts: flags & 8 != 0,
            include_non_contacts: flags & 16 != 0,
            include_bots: flags & 32 != 0,
            include_groups: flags & 64 != 0,
            include_channels: flags & 128 != 0,
            is_shareable: flags & (1 << 11) != 0,
            has_my_invites: flags & (1 << 12) != 0,
            animate_title: flags & (1 << 15) != 0,
            ..DialogFilter::new()
        };
        let has_pinned = flags & (1 << 8) != 0;
        let has_included = flags & (1 << 9) != 0;
        let has_excluded = flags & (1 << 10) != 0;
        let has_color_id = flags & (1 << 13) != 0;
        let has_title_entities = flags & (1 << 14) != 0;
        if flags & !((1u32 << 16) - 1) != 0 {
            reader.set_error();
        }
        filter.dialog_filter_id = reader.fetch_int();
        filter.title_text = reader.fetch_string();
        if has_title_entities {
            filter.title_entities = parse_entities(reader);
            // `keep_only_custom_emoji(title_)`.
            filter.title_entities.retain(|entity| entity.type_ == ENTITY_CUSTOM_EMOJI);
        }
        filter.emoji = reader.fetch_string();
        if has_pinned {
            filter.pinned_dialog_ids = parse_input_dialog_ids(reader);
        }
        if has_included {
            filter.included_dialog_ids = parse_input_dialog_ids(reader);
        }
        if has_excluded {
            filter.excluded_dialog_ids = parse_input_dialog_ids(reader);
        }
        if has_color_id {
            filter.color_id = reader.fetch_int();
        }
        filter
    }
}

pub fn store_entities(entities: &[Entity], writer: &mut TlWriter) {
    writer.store_vector_len(entities.len());
    for entity in entities {
        entity.store(writer);
    }
}

pub fn parse_entities(reader: &mut TlReader) -> Vec<Entity> {
    let Some(count) = reader.fetch_vector_len() else {
        return Vec::new();
    };
    let mut entities = Vec::with_capacity(count.min(1024));
    for _ in 0..count {
        entities.push(Entity::parse(reader));
    }
    entities
}

pub fn store_input_dialog_ids(ids: &[InputDialogId], writer: &mut TlWriter) {
    writer.store_vector_len(ids.len());
    for id in ids {
        id.store(writer);
    }
}

pub fn parse_input_dialog_ids(reader: &mut TlReader) -> Vec<InputDialogId> {
    let Some(count) = reader.fetch_vector_len() else {
        return Vec::new();
    };
    let mut ids = Vec::with_capacity(count.min(1024));
    for _ in 0..count {
        ids.push(InputDialogId::parse(reader));
    }
    ids
}