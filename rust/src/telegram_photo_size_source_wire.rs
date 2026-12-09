//! The `PhotoSizeSource` TL wire (`td/telegram/PhotoSizeSource.hpp:19-201`):
//! the variant offset plus one of ten member payloads.
//!
//!   0 Legacy                     int64 secret (store is UNREACHABLE)
//!   1 Thumbnail                  int32 file_type, int32 thumbnail_type
//!   2 DialogPhotoSmall           int64 dialog_id, int64 dialog_access_hash
//!   3 DialogPhotoBig             the same
//!   4 StickerSetThumbnail        int64 sticker_set_id, int64 access_hash
//!   5 FullLegacy                 int64 volume_id, int64 secret, int32 local_id
//!   6 DialogPhotoSmallLegacy     dialog photo + int64 volume_id + int32 local_id
//!   7 DialogPhotoBigLegacy       the same
//!   8 StickerSetThumbnailLegacy  int64 id, int64 access_hash, int64 volume_id, int32 local_id
//!   9 StickerSetThumbnailVersion int64 id, int64 access_hash, int32 version
//!
//! Every validation is `set_error` after the field was read: the thumbnail's
//! file type must be in `[0, 29)` (rejected before it is assigned and before
//! `thumbnail_type` is read), `thumbnail_type` must be in `[0, 128)` (the value
//! is kept), a dialog id must not be None or SecretChat, and a legacy
//! `local_id` must not be negative. The outer parse rejects offsets 0 and 4 at
//! `version >= 32` (`Version::RemovePhotoVolumeAndLocalId`), after the payload.
//! An invalid offset leaves the default source (offset -1), whose store writes
//! `ffffffff`.

#![allow(dead_code)]

use crate::telegram_dialog_id::{DialogId, DialogType};
use crate::tl_binary::{TlReader, TlWriter};

/// `static_cast<int32>(td::Version::RemovePhotoVolumeAndLocalId)`, measured as 32.
pub const VERSION_REMOVE_PHOTO_VOLUME_AND_LOCAL_ID: i32 = 32;

/// `static_cast<int32>(FileType::Size)` (`FileType.h:17-47`).
pub const FILE_TYPE_SIZE: i32 = 29;

/// `static_cast<int32>(FileType::None)`: the enum's last value and the
/// `Thumbnail::file_type` default, kept when the parse rejects a raw type.
pub const FILE_TYPE_NONE: i32 = 30;

/// `PhotoSizeType::parse`'s bound (`PhotoSizeType.hpp:23-28`).
pub const MAX_PHOTO_SIZE_TYPE: i32 = 128;

/// `td::PhotoSizeSource` (`PhotoSizeSource.h:21-259`).
#[derive(Clone, PartialEq, Eq, Debug)]
pub enum PhotoSizeSourceWire {
    Default,
    Legacy {
        secret: i64,
    },
    Thumbnail {
        file_type: i32,
        thumbnail_type: i32,
    },
    DialogPhotoSmall {
        dialog_id: i64,
        dialog_access_hash: i64,
    },
    DialogPhotoBig {
        dialog_id: i64,
        dialog_access_hash: i64,
    },
    StickerSetThumbnail {
        sticker_set_id: i64,
        sticker_set_access_hash: i64,
    },
    FullLegacy {
        volume_id: i64,
        secret: i64,
        local_id: i32,
    },
    DialogPhotoSmallLegacy {
        dialog_id: i64,
        dialog_access_hash: i64,
        volume_id: i64,
        local_id: i32,
    },
    DialogPhotoBigLegacy {
        dialog_id: i64,
        dialog_access_hash: i64,
        volume_id: i64,
        local_id: i32,
    },
    StickerSetThumbnailLegacy {
        sticker_set_id: i64,
        sticker_set_access_hash: i64,
        volume_id: i64,
        local_id: i32,
    },
    StickerSetThumbnailVersion {
        sticker_set_id: i64,
        sticker_set_access_hash: i64,
        version: i32,
    },
}

impl Default for PhotoSizeSourceWire {
    fn default() -> Self {
        Self::Default
    }
}

/// `DialogPhoto::parse`'s dialog check (`PhotoSizeSource.hpp:54-66`).
fn fetch_dialog_photo(reader: &mut TlReader) -> (i64, i64) {
    let dialog_id = reader.fetch_long();
    let dialog_access_hash = reader.fetch_long();
    let dialog_type = DialogId::from_int64(dialog_id).get_type();
    if matches!(dialog_type, DialogType::SecretChat | DialogType::None) {
        reader.set_error();
    }
    (dialog_id, dialog_access_hash)
}

impl PhotoSizeSourceWire {
    /// `Variant::get_offset()`: 0..9 for a member, -1 for the default source.
    pub fn offset(&self) -> i32 {
        match self {
            Self::Default => -1,
            Self::Legacy { .. } => 0,
            Self::Thumbnail { .. } => 1,
            Self::DialogPhotoSmall { .. } => 2,
            Self::DialogPhotoBig { .. } => 3,
            Self::StickerSetThumbnail { .. } => 4,
            Self::FullLegacy { .. } => 5,
            Self::DialogPhotoSmallLegacy { .. } => 6,
            Self::DialogPhotoBigLegacy { .. } => 7,
            Self::StickerSetThumbnailLegacy { .. } => 8,
            Self::StickerSetThumbnailVersion { .. } => 9,
        }
    }

    /// `PhotoSizeSource::store` (`PhotoSizeSource.hpp:181-184`): the variant
    /// offset and the member's own store. The legacy member is `UNREACHABLE()`.
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_int(self.offset());
        match self {
            Self::Default => {}
            Self::Legacy { .. } => unreachable!("PhotoSizeSource::Legacy::store is UNREACHABLE"),
            Self::Thumbnail { file_type, thumbnail_type } => {
                writer.store_int(*file_type);
                writer.store_int(*thumbnail_type);
            }
            Self::DialogPhotoSmall { dialog_id, dialog_access_hash }
            | Self::DialogPhotoBig { dialog_id, dialog_access_hash } => {
                writer.store_long(*dialog_id);
                writer.store_long(*dialog_access_hash);
            }
            Self::StickerSetThumbnail { sticker_set_id, sticker_set_access_hash } => {
                writer.store_long(*sticker_set_id);
                writer.store_long(*sticker_set_access_hash);
            }
            Self::FullLegacy { volume_id, secret, local_id } => {
                writer.store_long(*volume_id);
                writer.store_long(*secret);
                writer.store_int(*local_id);
            }
            Self::DialogPhotoSmallLegacy { dialog_id, dialog_access_hash, volume_id, local_id }
            | Self::DialogPhotoBigLegacy { dialog_id, dialog_access_hash, volume_id, local_id } => {
                writer.store_long(*dialog_id);
                writer.store_long(*dialog_access_hash);
                writer.store_long(*volume_id);
                writer.store_int(*local_id);
            }
            Self::StickerSetThumbnailLegacy {
                sticker_set_id,
                sticker_set_access_hash,
                volume_id,
                local_id,
            } => {
                writer.store_long(*sticker_set_id);
                writer.store_long(*sticker_set_access_hash);
                writer.store_long(*volume_id);
                writer.store_int(*local_id);
            }
            Self::StickerSetThumbnailVersion { sticker_set_id, sticker_set_access_hash, version } => {
                writer.store_long(*sticker_set_id);
                writer.store_long(*sticker_set_access_hash);
                writer.store_int(*version);
            }
        }
    }

    /// `PhotoSizeSource::parse` (`PhotoSizeSource.hpp:186-200`) plus the member
    /// parsers. An invalid offset is rejected after its four bytes and leaves
    /// the default source.
    pub fn parse(reader: &mut TlReader, version: i32) -> Self {
        let offset = reader.fetch_int();
        let source = match offset {
            0 => Self::Legacy { secret: reader.fetch_long() },
            1 => {
                let raw_type = reader.fetch_int();
                if raw_type < 0 || raw_type >= FILE_TYPE_SIZE {
                    // The file type keeps its default (FileType::None) and
                    // `thumbnail_type` is not read.
                    reader.set_error();
                    Self::Thumbnail { file_type: FILE_TYPE_NONE, thumbnail_type: 0 }
                } else {
                    let thumbnail_type = reader.fetch_int();
                    if thumbnail_type < 0 || thumbnail_type >= MAX_PHOTO_SIZE_TYPE {
                        reader.set_error();
                    }
                    Self::Thumbnail { file_type: raw_type, thumbnail_type }
                }
            }
            2 => {
                let (dialog_id, dialog_access_hash) = fetch_dialog_photo(reader);
                Self::DialogPhotoSmall { dialog_id, dialog_access_hash }
            }
            3 => {
                let (dialog_id, dialog_access_hash) = fetch_dialog_photo(reader);
                Self::DialogPhotoBig { dialog_id, dialog_access_hash }
            }
            4 => Self::StickerSetThumbnail {
                sticker_set_id: reader.fetch_long(),
                sticker_set_access_hash: reader.fetch_long(),
            },
            5 => Self::FullLegacy {
                volume_id: reader.fetch_long(),
                secret: reader.fetch_long(),
                local_id: reader.fetch_int(),
            },
            6 => {
                let (dialog_id, dialog_access_hash) = fetch_dialog_photo(reader);
                let volume_id = reader.fetch_long();
                let local_id = reader.fetch_int();
                if local_id < 0 {
                    reader.set_error();
                }
                Self::DialogPhotoSmallLegacy { dialog_id, dialog_access_hash, volume_id, local_id }
            }
            7 => {
                let (dialog_id, dialog_access_hash) = fetch_dialog_photo(reader);
                let volume_id = reader.fetch_long();
                let local_id = reader.fetch_int();
                if local_id < 0 {
                    reader.set_error();
                }
                Self::DialogPhotoBigLegacy { dialog_id, dialog_access_hash, volume_id, local_id }
            }
            8 => {
                let sticker_set_id = reader.fetch_long();
                let sticker_set_access_hash = reader.fetch_long();
                let volume_id = reader.fetch_long();
                let local_id = reader.fetch_int();
                if local_id < 0 {
                    reader.set_error();
                }
                Self::StickerSetThumbnailLegacy { sticker_set_id, sticker_set_access_hash, volume_id, local_id }
            }
            9 => Self::StickerSetThumbnailVersion {
                sticker_set_id: reader.fetch_long(),
                sticker_set_access_hash: reader.fetch_long(),
                version: reader.fetch_int(),
            },
            _ => {
                reader.set_error();
                Self::Default
            }
        };
        if reader.ok()
            && version >= VERSION_REMOVE_PHOTO_VOLUME_AND_LOCAL_ID
            && (offset == 0 || offset == 4)
        {
            reader.set_error();
        }
        source
    }
}
