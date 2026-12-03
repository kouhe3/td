//! `td/telegram/BotVerifierSettings.hpp:16-58`: the `store`/`parse` templates.
//!
//! Wire: a `uint32` of three flags — bit 0 `has_description`
//! (`!description_.text.empty()`), bit 1 `can_modify_custom_description_`
//! (copied), bit 2 `has_description_entities`
//! (`!description_.entities.empty()`) — then the `CustomEmojiId` icon (a bare
//! `int64`, never validated), the company string, the optional description text
//! and the optional `vector<MessageEntity>`.
//!
//! The fields are written and read directly, so `FormattedText`'s pair — and
//! its `remove_empty_entities` — never runs here: an entity with an empty or
//! out-of-range span survives the round trip. Nothing in the pair can abort.

#![allow(dead_code)]

use crate::telegram_dialog_filter::Entity;
use crate::tl_binary::{TlReader, TlWriter};

/// `td/telegram/BotVerifierSettings.h:23-76`.
#[derive(Clone, Default)]
pub struct BotVerifierSettings {
    pub icon: i64,
    pub company: Vec<u8>,
    pub text: Vec<u8>,
    pub entities: Vec<Entity>,
    pub can_modify_custom_description: bool,
}

impl BotVerifierSettings {
    pub fn store(&self, writer: &mut TlWriter) {
        let has_description = !self.text.is_empty();
        let has_description_entities = !self.entities.is_empty();
        let flags = u32::from(has_description)
            | (u32::from(self.can_modify_custom_description) << 1)
            | (u32::from(has_description_entities) << 2);
        writer.store_uint(flags);
        writer.store_long(self.icon);
        writer.store_string(&self.company);
        if has_description {
            writer.store_string(&self.text);
        }
        if has_description_entities {
            writer.store_vector_len(self.entities.len());
            for entity in &self.entities {
                entity.store(writer);
            }
        }
    }

    pub fn parse(reader: &mut TlReader) -> BotVerifierSettings {
        let flags = reader.fetch_uint();
        if flags & !0x7 != 0 {
            reader.set_error();
        }
        let has_description = flags & 1 != 0;
        let has_description_entities = flags & 4 != 0;
        let mut settings = BotVerifierSettings {
            icon: reader.fetch_long(),
            company: reader.fetch_string(),
            can_modify_custom_description: flags & 2 != 0,
            ..Default::default()
        };
        if has_description {
            settings.text = reader.fetch_string();
        }
        if has_description_entities {
            if let Some(size) = reader.fetch_vector_len() {
                settings.entities.reserve(size);
                for _ in 0..size {
                    settings.entities.push(Entity::parse(reader));
                }
            }
        }
        settings
    }
}