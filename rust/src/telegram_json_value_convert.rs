//! `td/telegram/JsonValue.cpp:62-138`: the two JSON converters and the object
//! member helper between the wire (`telegram_api`) and the API (`td_api`) JSON
//! trees.
//!
//! `convert_json_value_object` is a pure copy of every leaf: a `jsonString`
//! keeps its bytes verbatim (no UTF-8 check, no `clean_input_string`), a
//! `jsonNumber` keeps the same IEEE754 bit pattern, and `jsonArray` /
//! `jsonObject` keep order and duplicates. It `CHECK`s a non-null argument, and
//! so does `convert_json_value_member_object` for each member (both the member
//! pointer and its value).
//!
//! `convert_json_value` maps a null pointer to `jsonNull`, and runs
//! `clean_input_string` (`td/telegram/misc.cpp:76-160`) on every string value
//! and — through `convert_json_value_member` — on every object key, clearing
//! the string when it fails (invalid UTF-8).
//!
//! `clean_input_string` is a port of `misc.cpp:76-160`; it is duplicated here
//! from `rust/src/text_entities.rs:919` only because a `src/bin` probe cannot
//! link the cdylib crate (the same choice `misc_probe.rs` makes). The lane's
//! own subject is the converters.
//!
//! `get_json_string` (`JsonValue.cpp:186-234`, `JsonableJsonValue` plus
//! `td/utils/JsonBuilder.cpp:60-131` and `JsonBuilder.h:97-131`) is here too,
//! because the wire direction has to show what survives into what the API
//! actually prints: an invalid UTF-8 string becomes `""`, an object member with
//! an invalid UTF-8 key is dropped, and a number is printed as
//! `FixedDouble(value, 6)` (std::fixed with 6 decimals).

#![allow(dead_code)]

/// A `telegram_api::JSONValue` tree. `Option` is the C++ `object_ptr`/`tl_object_ptr`,
/// so a null element or member is representable exactly like it is in C++.
pub enum WireValue {
    Null,
    Bool(bool),
    Number(f64),
    Str(Vec<u8>),
    Array(Vec<Option<Box<WireValue>>>),
    Object(Vec<Option<Box<WireMember>>>),
}

pub struct WireMember {
    pub key: Vec<u8>,
    pub value: Option<Box<WireValue>>,
}

/// A `td_api::JsonValue` tree, again with `Option` for `object_ptr`.
pub enum TdValue {
    Null,
    Bool(bool),
    Number(f64),
    Str(Vec<u8>),
    Array(Vec<Option<Box<TdValue>>>),
    Object(Vec<Option<Box<TdMember>>>),
}

pub struct TdMember {
    pub key: Vec<u8>,
    pub value: Option<Box<TdValue>>,
}

/// `JsonValue.cpp:62-90`, `convert_json_value_object`: a copy of the leaves, no
/// string cleaning at all.
pub fn convert_json_value_object(json_value: Option<Box<WireValue>>) -> TdValue {
    let json_value = json_value.expect("json_value != nullptr");
    match *json_value {
        WireValue::Null => TdValue::Null,
        WireValue::Bool(value) => TdValue::Bool(value),
        WireValue::Number(value) => TdValue::Number(value),
        WireValue::Str(value) => TdValue::Str(value),
        WireValue::Array(values) => TdValue::Array(
            values
                .into_iter()
                .map(|value| Some(Box::new(convert_json_value_object(value))))
                .collect(),
        ),
        WireValue::Object(members) => TdValue::Object(
            members
                .into_iter()
                .map(convert_json_value_member_object)
                .collect(),
        ),
    }
}

/// `JsonValue.cpp:58-60`, `convert_json_value_member_object`: `CHECK`s the
/// member pointer, then converts the key byte for byte and the value.
fn convert_json_value_member_object(member: Option<Box<WireMember>>) -> Option<Box<TdMember>> {
    let member = member.expect("json_object_value != nullptr");
    Some(Box::new(TdMember {
        key: member.key,
        value: Some(Box::new(convert_json_value_object(member.value))),
    }))
}

/// `JsonValue.cpp:92-122`, `convert_json_value`: a null pointer is `jsonNull`;
/// every string value and object key goes through `clean_input_string` and is
/// cleared when that fails.
pub fn convert_json_value(json_value: Option<Box<TdValue>>) -> WireValue {
    let Some(json_value) = json_value else {
        return WireValue::Null;
    };
    match *json_value {
        TdValue::Null => WireValue::Null,
        TdValue::Bool(value) => WireValue::Bool(value),
        TdValue::Number(value) => WireValue::Number(value),
        TdValue::Str(mut value) => {
            if !clean_input_string(&mut value) {
                value.clear();
            }
            WireValue::Str(value)
        }
        TdValue::Array(values) => WireValue::Array(
            values
                .into_iter()
                .map(|value| Some(Box::new(convert_json_value(value))))
                .collect(),
        ),
        TdValue::Object(members) => WireValue::Object(
            members
                .into_iter()
                .map(convert_json_value_member)
                .collect(),
        ),
    }
}

/// `JsonValue.cpp:92-101`, `convert_json_value_member`: the key is cleaned with
/// the same `clean_input_string` rule as a string value and cleared on failure.
fn convert_json_value_member(member: Option<Box<TdMember>>) -> Option<Box<WireMember>> {
    let mut member = member.expect("json_object_member != nullptr");
    if !clean_input_string(&mut member.key) {
        member.key.clear();
    }
    Some(Box::new(WireMember {
        key: member.key,
        value: Some(Box::new(convert_json_value(member.value))),
    }))
}

// --- td/telegram/misc.cpp:76-160 --------------------------------------------

fn utf8_is_first_code_unit(byte: u8) -> bool {
    byte & 0xc0 != 0x80
}

/// `misc.cpp:59-73`, `replace_offending_characters`: in a run of U+200E/U+200F
/// all but the last become U+200C. `clean_input_string` already removes
/// U+200E/U+200F (their third byte is 0x8e/0x8f, inside the removed
/// U+2028..U+202E range), so this is unreachable from `convert_json_value`.
fn replace_offending_characters(text: &mut [u8]) {
    let mut pos = 0;
    while pos < text.len() {
        if text[pos] == 0xe2
            && text.get(pos + 1) == Some(&0x80)
            && matches!(text.get(pos + 2), Some(&0x8e) | Some(&0x8f))
        {
            while text.get(pos + 3) == Some(&0xe2)
                && text.get(pos + 4) == Some(&0x80)
                && matches!(text.get(pos + 5), Some(&0x8e) | Some(&0x8f))
            {
                text[pos + 2] = 0x8c;
                pos += 3;
            }
            pos += 2;
        }
        pos += 1;
    }
}

pub const TEXT_LENGTH_LIMIT: usize = 35000; // server-side limit

/// `misc.cpp:76-160`, `clean_input_string`: `false` means invalid UTF-8 (the
/// caller clears the string). Otherwise: U+0000..U+001F become a space except
/// `\n` (kept) and `\r` (removed), U+2028..U+202E and the combining vertical
/// lines U+0333/U+033F/U+034A are removed, everything else is kept, and the
/// output stops at the first character end at or past `TEXT_LENGTH_LIMIT - 3`.
pub fn clean_input_string(text: &mut Vec<u8>) -> bool {
    if std::str::from_utf8(text).is_err() {
        return false;
    }

    let size = text.len();
    let mut new_size = 0usize;
    let mut pos = 0usize;
    while pos < size {
        let c = text[pos];
        match c {
            // remove control characters, but allow '\n' and ignore '\r'
            0..=9 | 11 | 12 | 14..=32 => {
                text[new_size] = b' ';
                new_size += 1;
            }
            b'\r' => {}
            _ => {
                // remove \xe2\x80[\xa8-\xae]
                if c == 0xe2
                    && pos + 2 < size
                    && text[pos + 1] == 0x80
                    && (0xa8..=0xae).contains(&text[pos + 2])
                {
                    pos += 2;
                } else if c == 0xcc && pos + 1 < size && matches!(text[pos + 1], 0xb3 | 0xbf | 0x8a) {
                    // remove vertical lines \xcc[\xb3\xbf\x8a]
                    pos += 1;
                } else {
                    text[new_size] = text[pos];
                    new_size += 1;
                }
            }
        }
        if new_size >= TEXT_LENGTH_LIMIT - 3 && utf8_is_first_code_unit(text[new_size - 1]) {
            new_size -= 1;
            break;
        }
        pos += 1;
    }

    text.truncate(new_size);
    replace_offending_characters(text);
    true
}

// --- td/telegram/JsonValue.cpp:186-234 (get_json_string) --------------------

/// `get_json_string`: `json_encode` over `JsonableJsonValue`.
pub fn get_json_string(json_value: Option<&TdValue>) -> Vec<u8> {
    let mut out = Vec::new();
    store_jsonable(json_value, &mut out);
    out
}

fn store_jsonable(value: Option<&TdValue>, out: &mut Vec<u8>) {
    let Some(value) = value else {
        out.extend_from_slice(b"null");
        return;
    };
    match value {
        TdValue::Null => out.extend_from_slice(b"null"),
        TdValue::Bool(flag) => out.extend_from_slice(if *flag { b"true" } else { b"false" }),
        TdValue::Number(number) => push_fixed_double(*number, out),
        TdValue::Str(bytes) => {
            // JsonableJsonValue logs the bad string and writes ""
            if std::str::from_utf8(bytes).is_err() {
                out.extend_from_slice(b"\"\"");
            } else {
                push_json_string(bytes, out);
            }
        }
        TdValue::Array(values) => {
            out.push(b'[');
            for (index, child) in values.iter().enumerate() {
                if index > 0 {
                    out.push(b',');
                }
                store_jsonable(child.as_deref(), out);
            }
            out.push(b']');
        }
        TdValue::Object(members) => {
            out.push(b'{');
            let mut first = true;
            for member in members {
                // a null member and a member with an invalid UTF-8 key are both skipped
                let Some(member) = member.as_deref() else {
                    continue;
                };
                if std::str::from_utf8(&member.key).is_err() {
                    continue;
                }
                if !first {
                    out.push(b',');
                }
                first = false;
                push_json_string(&member.key, out);
                out.push(b':');
                store_jsonable(member.value.as_deref(), out);
            }
            out.push(b'}');
        }
    }
}

/// `JsonBuilder.h:127-129`: `operator<<(double)` is `FixedDouble(x, 6)`, that is
/// `std::fixed` with precision 6. A finite value is Rust's `{:.6}` (both are
/// exact and the binary value can never tie at the 7th decimal); the
/// non-finite spellings are the stream's `inf`/`-inf`/`nan`/`-nan`.
fn push_fixed_double(value: f64, out: &mut Vec<u8>) {
    if value.is_nan() {
        if value.is_sign_negative() {
            out.extend_from_slice(b"-nan");
        } else {
            out.extend_from_slice(b"nan");
        }
    } else if value.is_infinite() {
        if value.is_sign_negative() {
            out.extend_from_slice(b"-inf");
        } else {
            out.extend_from_slice(b"inf");
        }
    } else {
        out.extend_from_slice(format!("{value:.6}").as_bytes());
    }
}

/// `JsonBuilder.cpp:60-131`, `operator<<(StringBuilder &, const JsonString &)`:
/// the seven short escapes, `\u00xx` for the rest of the control range, and
/// `\uXXXX` (surrogate pairs above U+FFFF) for every non-ASCII code point. The
/// caller has already checked UTF-8.
fn push_json_string(bytes: &[u8], out: &mut Vec<u8>) {
    let text = std::str::from_utf8(bytes).expect("UTF-8 is checked by the caller");
    out.push(b'"');
    for c in text.chars() {
        match c {
            '"' => out.extend_from_slice(b"\\\""),
            '\\' => out.extend_from_slice(b"\\\\"),
            '\u{8}' => out.extend_from_slice(b"\\b"),
            '\u{c}' => out.extend_from_slice(b"\\f"),
            '\n' => out.extend_from_slice(b"\\n"),
            '\r' => out.extend_from_slice(b"\\r"),
            '\t' => out.extend_from_slice(b"\\t"),
            c if (c as u32) < 0x20 => push_json_one_char(c as u32, out),
            c if (c as u32) < 0x80 => out.push(c as u8),
            c => push_json_char(c as u32, out),
        }
    }
    out.push(b'"');
}

/// `JsonBuilder.h:102-108`, `JsonOneChar`: `\u` plus four lowercase hex digits.
fn push_json_one_char(code: u32, out: &mut Vec<u8>) {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    out.extend_from_slice(b"\\u");
    out.push(DIGITS[(code >> 12) as usize & 15]);
    out.push(DIGITS[(code >> 8) as usize & 15]);
    out.push(DIGITS[(code >> 4) as usize & 15]);
    out.push(DIGITS[code as usize & 15]);
}

/// `JsonBuilder.h:116-130`, `JsonChar`: BMP code points go out as one
/// `JsonOneChar`, everything above as a surrogate pair.
fn push_json_char(code: u32, out: &mut Vec<u8>) {
    if code < 0x10000 {
        push_json_one_char(code, out);
    } else {
        push_json_one_char(0xd7c0 + (code >> 10), out);
        push_json_one_char(0xdc00 + (code & 0x3ff), out);
    }
}