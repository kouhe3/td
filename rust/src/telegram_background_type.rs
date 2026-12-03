//! `td/telegram/BackgroundType.hpp:14-94` plus `BackgroundFill`'s type rule
//! (`td/telegram/BackgroundType.h:19-70`): the `store`/`parse` templates.
//!
//! Wire: a `uint32` of seven flags in `STORE_FLAG` order — is_blurred,
//! is_moving, has_fill (`top_color_ != 0 || bottom_color_ != 0`),
//! has_intensity (`intensity_ != 0`), is_gradient (`get_type() == Gradient`),
//! is_freeform_gradient (`get_type() == FreeformGradient`), has_theme_name.
//! Then `type_` (`int32`, cast, never validated), the fill colors (four `int32`s
//! for a freeform fill, otherwise `top_color_` and, for a gradient,
//! `bottom_color_` + `rotation_angle_`), the optional `intensity_` and the
//! optional theme name.
//!
//! `BackgroundFill::get_type()` checks `third_color_ != -1` first (freeform),
//! then `top_color_ == bottom_color_` (solid), else gradient. On `parse` the
//! solid branch copies `top_color_` into `bottom_color_`, so a solid fill stays
//! solid; a gradient bit whose colors are equal collapses to solid, and a
//! freeform bit whose third color is `-1` collapses to solid/gradient.
//!
//! The defaults matter: `BackgroundType`'s `type_` defaults to `Fill` (not 0)
//! and both extra fill colors default to `-1`.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `BackgroundType.h:77`: `Wallpaper`, `Pattern`, `Fill`, `ChatTheme`.
pub const TYPE_WALLPAPER: i32 = 0;
pub const TYPE_PATTERN: i32 = 1;
pub const TYPE_FILL: i32 = 2;
pub const TYPE_CHAT_THEME: i32 = 3;

/// `BackgroundFill::Type` (`BackgroundType.h:47`).
pub const FILL_SOLID: i32 = 0;
pub const FILL_GRADIENT: i32 = 1;
pub const FILL_FREEFORM_GRADIENT: i32 = 2;

#[derive(Clone)]
pub struct BackgroundFill {
    pub top_color: i32,
    pub bottom_color: i32,
    pub rotation_angle: i32,
    pub third_color: i32,
    pub fourth_color: i32,
}

impl Default for BackgroundFill {
    fn default() -> Self {
        BackgroundFill { top_color: 0, bottom_color: 0, rotation_angle: 0, third_color: -1, fourth_color: -1 }
    }
}

impl BackgroundFill {
    /// `get_type()` (`BackgroundType.h:48-56`), branch order included.
    pub fn get_type(&self) -> i32 {
        if self.third_color != -1 {
            return FILL_FREEFORM_GRADIENT;
        }
        if self.top_color == self.bottom_color {
            return FILL_SOLID;
        }
        FILL_GRADIENT
    }
}

#[derive(Clone)]
pub struct BackgroundType {
    pub type_: i32,
    pub is_blurred: bool,
    pub is_moving: bool,
    pub intensity: i32,
    pub fill: BackgroundFill,
    pub theme_name: Vec<u8>,
}

impl Default for BackgroundType {
    fn default() -> Self {
        BackgroundType {
            type_: TYPE_FILL,
            is_blurred: false,
            is_moving: false,
            intensity: 0,
            fill: BackgroundFill::default(),
            theme_name: Vec::new(),
        }
    }
}

impl BackgroundType {
    pub fn store(&self, writer: &mut TlWriter) {
        let has_fill = self.fill.top_color != 0 || self.fill.bottom_color != 0;
        let has_intensity = self.intensity != 0;
        let fill_type = self.fill.get_type();
        let is_gradient = fill_type == FILL_GRADIENT;
        let is_freeform_gradient = fill_type == FILL_FREEFORM_GRADIENT;
        let has_theme_name = !self.theme_name.is_empty();
        let mut flags = 0u32;
        for (index, flag) in [
            self.is_blurred,
            self.is_moving,
            has_fill,
            has_intensity,
            is_gradient,
            is_freeform_gradient,
            has_theme_name,
        ]
        .iter()
        .enumerate()
        {
            if *flag {
                flags |= 1 << index;
            }
        }
        writer.store_uint(flags);
        writer.store_int(self.type_);
        if is_freeform_gradient {
            writer.store_int(self.fill.top_color);
            writer.store_int(self.fill.bottom_color);
            writer.store_int(self.fill.third_color);
            writer.store_int(self.fill.fourth_color);
        } else if has_fill {
            writer.store_int(self.fill.top_color);
            if is_gradient {
                writer.store_int(self.fill.bottom_color);
                writer.store_int(self.fill.rotation_angle);
            }
        }
        if has_intensity {
            writer.store_int(self.intensity);
        }
        if has_theme_name {
            writer.store_string(&self.theme_name);
        }
    }

    pub fn parse(reader: &mut TlReader) -> BackgroundType {
        let flags = reader.fetch_uint();
        let is_blurred = flags & 1 != 0;
        let is_moving = flags & 2 != 0;
        let has_fill = flags & 4 != 0;
        let has_intensity = flags & 8 != 0;
        let is_gradient = flags & 16 != 0;
        let is_freeform_gradient = flags & 32 != 0;
        let has_theme_name = flags & 64 != 0;
        if flags & !0x7f != 0 {
            reader.set_error();
        }
        let mut background = BackgroundType::default();
        background.is_blurred = is_blurred;
        background.is_moving = is_moving;
        background.type_ = reader.fetch_int();
        if is_freeform_gradient {
            background.fill.top_color = reader.fetch_int();
            background.fill.bottom_color = reader.fetch_int();
            background.fill.third_color = reader.fetch_int();
            background.fill.fourth_color = reader.fetch_int();
        } else if has_fill {
            background.fill.top_color = reader.fetch_int();
            if is_gradient {
                background.fill.bottom_color = reader.fetch_int();
                background.fill.rotation_angle = reader.fetch_int();
            } else {
                background.fill.bottom_color = background.fill.top_color;
            }
        }
        if has_intensity {
            background.intensity = reader.fetch_int();
        }
        if has_theme_name {
            background.theme_name = reader.fetch_string();
        }
        background
    }
}