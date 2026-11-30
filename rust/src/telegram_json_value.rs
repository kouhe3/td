//! `td/telegram/JsonValue.cpp:199-246`: the five `get_json_value_*` accessors.
//!
//! Each accessor `CHECK`s that its argument is not null and then dispatches on
//! the TL constructor id. A type miss returns the accessor's default
//! (`false`/`0`/`0`/`0.0`/`""`) and logs through `LOG(ERROR)`; that stderr text
//! is not part of the lane's criteria. `_long` is the only one with two arms:
//! a `jsonString` goes through `to_integer<int64>` (`td/utils/misc.h:157-182`)
//! while a `jsonNumber` is a plain `static_cast<int64>`.
//!
//! `jsonValueNull` is not representable here: the lane's grammar never builds
//! one (a null *pointer* is its own `--check` case), and it would take exactly
//! the type-miss path that `Array`/`Object` already cover.

#![allow(dead_code)]

/// The five `JSONValue` constructors the lane's grammar can build. The probe
/// makes one copy per accessor call, because each accessor consumes its
/// argument (`object_ptr&&`), exactly like the C++ call site.
#[derive(Clone)]
pub enum JsonValue {
    Bool(bool),
    Number(f64),
    Str(Vec<u8>),
    Array,
    Object,
    /// Built by the group-call-message grammar; every accessor's type-miss arm
    /// (the same arm `Array`/`Object` take) is exactly what a null takes too.
    Null,
}

/// `td/utils/misc.h:157-182`, `to_integer<int64>`: an optional leading `-`
/// followed by as many digits as are there, accumulated with uint64 wrapping;
/// a magnitude above INT64_MAX is two's-complement negated with the sign
/// flipped, and one that is *still* above it saturates to INT64_MIN. Anything
/// after the first non-digit is ignored, so `"12abc"` and `"12 34"` are `12`
/// and `" 12"`, `"+12"`, `"0x10"` are `0`. `JsonValue::Str` is bytes, so this
/// parses bytes and never looks at UTF-8 validity.
fn to_integer_i64(bytes: &[u8]) -> i64 {
    let mut value: u64 = 0;
    let mut pos = 0;
    let mut is_negative = false;
    if bytes.first() == Some(&b'-') {
        is_negative = true;
        pos = 1;
    }
    while pos < bytes.len() && bytes[pos].is_ascii_digit() {
        value = value
            .wrapping_mul(10)
            .wrapping_add(u64::from(bytes[pos] - b'0'));
        pos += 1;
    }
    if value > i64::MAX as u64 {
        value = (!value).wrapping_add(1);
        is_negative = !is_negative;
        if value > i64::MAX as u64 {
            return i64::MIN;
        }
    }
    let value = value as i64;
    if is_negative {
        value.wrapping_neg()
    } else {
        value
    }
}

/// `static_cast<int32>(double)` in this build is `cvttsd2si`, which returns the
/// INT32_MIN sentinel for NaN and for anything whose truncation is outside
/// [INT32_MIN, INT32_MAX]. Rust's `as` saturates instead, so the sentinel is
/// spelled out; the oracle's `inf`, NaN and 2^53 rows measure it.
fn double_to_i32(value: f64) -> i32 {
    let truncated = value.trunc();
    if truncated.is_nan() || truncated < -2147483648.0 || truncated >= 2147483648.0 {
        i32::MIN
    } else {
        truncated as i32
    }
}

/// Same `cvttsd2si` rule for the 64-bit conversion (`_long`'s number arm and
/// the `static_cast<int64>` it makes). 2^63 is exactly representable, so the
/// upper bound is that power of two, exclusive.
fn double_to_i64(value: f64) -> i64 {
    let truncated = value.trunc();
    if truncated.is_nan() || truncated < -9223372036854775808.0 || truncated >= 9223372036854775808.0 {
        i64::MIN
    } else {
        truncated as i64
    }
}

pub fn get_json_value_bool(json_value: Option<JsonValue>, _name: &str) -> bool {
    match json_value.expect("json_value != nullptr") {
        JsonValue::Bool(value) => value,
        _ => false,
    }
}

pub fn get_json_value_int(json_value: Option<JsonValue>, _name: &str) -> i32 {
    match json_value.expect("json_value != nullptr") {
        JsonValue::Number(value) => double_to_i32(value),
        _ => 0,
    }
}

pub fn get_json_value_long(json_value: Option<JsonValue>, _name: &str) -> i64 {
    match json_value.expect("json_value != nullptr") {
        JsonValue::Str(value) => to_integer_i64(&value),
        JsonValue::Number(value) => double_to_i64(value),
        _ => 0,
    }
}

pub fn get_json_value_double(json_value: Option<JsonValue>, _name: &str) -> f64 {
    match json_value.expect("json_value != nullptr") {
        JsonValue::Number(value) => value,
        _ => 0.0,
    }
}

pub fn get_json_value_string(json_value: Option<JsonValue>, _name: &str) -> Vec<u8> {
    match json_value.expect("json_value != nullptr") {
        JsonValue::Str(value) => value,
        _ => Vec::new(),
    }
}