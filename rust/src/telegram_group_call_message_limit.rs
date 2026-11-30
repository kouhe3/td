//! `td/telegram/GroupCallMessageLimit.cpp`: the two structs over wire JSON.
//!
//! The JSON accessors themselves are `telegram_json_value.rs` (round 100);
//! this module only adds the four things the .cpp does on top of them:
//!
//!   * the member walk: only the exact keys `stars`, `pin_period`,
//!     `text_length_max`, `emoji_max`, `color1`, `color2`, `color_bg` are read,
//!     in member order, so a duplicate key lets the last one win. Note the wire
//!     key is `text_length_max` while the field is `max_text_length_`: the key
//!     `max_text_length` is silently ignored;
//!   * `stars` through `StarManager::get_star_count` (clamp to +-2^51, any
//!     negative to 0), the three int fields through `static_cast<int32>`, the
//!     three colors through `hex_to_integer_safe<uint32>` (bad hex and
//!     > 0xFFFFFF become 0);
//!   * the validity predicate and the two td_api object builders;
//!   * `GroupCallMessageLimits`: a non-array (null included) yields an EMPTY
//!     vector; an array keeps valid, strictly decreasing entries and appends
//!     `basic()` unless the last entry already has star 0; `get_level` has no
//!     matching branch for a star count below every level.

#![allow(dead_code)]

use crate::telegram_json_value::{
    get_json_value_int, get_json_value_long, get_json_value_string, JsonValue,
};

pub const GROUP_CALL_MESSAGE_LEVEL_ID: i32 = 994685918;
pub const UPDATE_GROUP_CALL_MESSAGE_LEVELS_ID: i32 = -882998951;

/// A wire `telegram_api::JSONValue`: the atom arms plus the two containers the
/// grammar can build. Object members keep their order and duplicates.
#[derive(Clone)]
pub enum WireValue {
    Atom(JsonValue),
    Object(Vec<(Vec<u8>, JsonValue)>),
    Array(Vec<WireValue>),
}

impl WireValue {
    pub fn atom(value: JsonValue) -> WireValue {
        WireValue::Atom(value)
    }

    pub fn object(members: Vec<(Vec<u8>, JsonValue)>) -> WireValue {
        WireValue::Object(members)
    }

    pub fn array(items: Vec<WireValue>) -> WireValue {
        WireValue::Array(items)
    }
}

/// `StarManager::get_star_count(amount)`: `allow_negative` is false at the only
/// call site here, so a negative amount is 0; otherwise clamp to +-2^51.
pub fn get_star_count(amount: i64) -> i64 {
    let max_amount = 1_i64 << 51;
    if amount < 0 {
        return 0;
    }
    if amount > max_amount {
        return max_amount;
    }
    amount
}

/// `td/utils/misc.h:231-249`, `hex_to_integer_safe<uint32>`: an empty string,
/// any non-hex digit or an overflow past `u32::MAX` is an error; callers map
/// every error to 0.
pub fn hex_to_integer_safe_u32(text: &[u8]) -> Option<u32> {
    if text.is_empty() {
        return None;
    }
    let mut value: u32 = 0;
    for &c in text {
        let digit = match c {
            b'0'..=b'9' => c - b'0',
            b'a'..=b'f' => c - b'a' + 10,
            b'A'..=b'F' => c - b'A' + 10,
            _ => return None,
        };
        if value > u32::MAX / 16 {
            return None;
        }
        value = value * 16 + u32::from(digit);
    }
    Some(value)
}

/// `is_valid_color`: `0 <= color <= 0xFFFFFF`.
pub fn is_valid_color(color: i32) -> bool {
    (0..=0xFFFFFF).contains(&color)
}

#[derive(Clone, Copy, Default)]
pub struct GroupCallMessageLimit {
    pub star_count: i64,
    pub pin_duration: i32,
    pub max_text_length: i32,
    pub max_emoji_count: i32,
    pub color1: i32,
    pub color2: i32,
    pub color_bg: i32,
}

impl GroupCallMessageLimit {
    /// `GroupCallMessageLimit(object_ptr<JSONValue>&&)`: a non-object leaves
    /// every field at its default. The members are consumed in order.
    pub fn from_wire(value: &WireValue) -> GroupCallMessageLimit {
        match value {
            WireValue::Object(members) => GroupCallMessageLimit::from_members(members),
            _ => GroupCallMessageLimit::default(),
        }
    }

    pub fn from_members(members: &[(Vec<u8>, JsonValue)]) -> GroupCallMessageLimit {
        let mut limit = GroupCallMessageLimit::default();
        for (key, value) in members {
            let value = Some(value.clone());
            match key.as_slice() {
                b"stars" => limit.star_count = get_star_count(get_json_value_long(value, "stars")),
                b"pin_period" => limit.pin_duration = get_json_value_int(value, "pin_period"),
                b"text_length_max" => limit.max_text_length = get_json_value_int(value, "text_length_max"),
                b"emoji_max" => limit.max_emoji_count = get_json_value_int(value, "emoji_max"),
                b"color1" => limit.color1 = read_color(value, "color1"),
                b"color2" => limit.color2 = read_color(value, "color2"),
                b"color_bg" => limit.color_bg = read_color(value, "color_bg"),
                _ => {}
            }
        }
        limit
    }

    pub fn basic() -> GroupCallMessageLimit {
        GroupCallMessageLimit {
            star_count: 0,
            pin_duration: 0,
            max_text_length: 30,
            max_emoji_count: 0,
            color1: 9788635,
            color2: 9788635,
            color_bg: 4786075,
        }
    }

    pub fn is_valid(&self) -> bool {
        self.star_count >= 0
            && self.pin_duration >= 0
            && self.max_text_length > 0
            && self.max_emoji_count >= 0
            && is_valid_color(self.color1)
            && is_valid_color(self.color2)
            && is_valid_color(self.color_bg)
    }

    /// `get_group_call_message_level_object()`: class id and the seven fields
    /// in declaration order.
    pub fn level_object(&self) -> (i32, i64, i32, i32, i32, i32, i32, i32) {
        (
            GROUP_CALL_MESSAGE_LEVEL_ID,
            self.star_count,
            self.pin_duration,
            self.max_text_length,
            self.max_emoji_count,
            self.color1,
            self.color2,
            self.color_bg,
        )
    }

    /// `operator<`: `lhs.star_count_ > rhs.star_count_`, i.e. reversed and blind
    /// to every other field.
    pub fn less(&self, other: &GroupCallMessageLimit) -> bool {
        self.star_count > other.star_count
    }
}

impl PartialEq for GroupCallMessageLimit {
    fn eq(&self, other: &GroupCallMessageLimit) -> bool {
        self.star_count == other.star_count
            && self.pin_duration == other.pin_duration
            && self.max_text_length == other.max_text_length
            && self.max_emoji_count == other.max_emoji_count
            && self.color1 == other.color1
            && self.color2 == other.color2
            && self.color_bg == other.color_bg
    }
}

impl Eq for GroupCallMessageLimit {}

/// `get_color` lambda: string accessor, hex parse, then the 0xFFFFFF bound.
fn read_color(value: Option<JsonValue>, name: &str) -> i32 {
    let text = get_json_value_string(value, name);
    match hex_to_integer_safe_u32(&text) {
        Some(color) if color <= 0xFFFFFF => color as i32,
        _ => 0,
    }
}

#[derive(Clone, Default)]
pub struct GroupCallMessageLimits {
    pub limits: Vec<GroupCallMessageLimit>,
}

impl GroupCallMessageLimits {
    /// `GroupCallMessageLimits(object_ptr<JSONValue>&&)`: a non-array returns
    /// with an empty vector, before the `basic()` append is ever reached.
    pub fn from_wire(value: &WireValue) -> GroupCallMessageLimits {
        let items = match value {
            WireValue::Array(items) => items,
            _ => return GroupCallMessageLimits::default(),
        };
        let mut limits: Vec<GroupCallMessageLimit> = Vec::new();
        for item in items {
            let limit = GroupCallMessageLimit::from_wire(item);
            if !limit.is_valid() {
                continue;
            }
            if let Some(back) = limits.last() {
                if !back.less(&limit) {
                    continue;
                }
            }
            limits.push(limit);
        }
        let needs_basic = match limits.last() {
            None => true,
            Some(back) => back.less(&GroupCallMessageLimit::basic()),
        };
        if needs_basic {
            limits.push(GroupCallMessageLimit::basic());
        }
        GroupCallMessageLimits { limits }
    }

    pub fn basic() -> GroupCallMessageLimits {
        GroupCallMessageLimits {
            limits: vec![GroupCallMessageLimit::basic()],
        }
    }

    /// `get_level`: the first level whose star count is `<= star_count`,
    /// reported as `size - index - 1`. The .cpp has no return for a miss, so
    /// this aborts like the oracle's `UNREACHABLE`.
    pub fn get_level(&self, star_count: i64) -> i32 {
        for (index, limit) in self.limits.iter().enumerate() {
            if star_count >= limit.star_count {
                return (self.limits.len() - index - 1) as i32;
            }
        }
        std::process::abort()
    }

    /// `get_update_group_call_message_levels_object()`: class id and the
    /// levels in vector order.
    pub fn update_object(&self) -> (i32, Vec<(i32, i64, i32, i32, i32, i32, i32, i32)>) {
        (
            UPDATE_GROUP_CALL_MESSAGE_LEVELS_ID,
            self.limits.iter().map(|limit| limit.level_object()).collect(),
        )
    }
}

impl PartialEq for GroupCallMessageLimits {
    fn eq(&self, other: &GroupCallMessageLimits) -> bool {
        self.limits == other.limits
    }
}

impl Eq for GroupCallMessageLimits {}