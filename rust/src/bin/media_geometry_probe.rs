// (Unofficial) Rust side of the `media_geometry` lane; the oracle is
// `tools/fixtures/media_geometry_probe.cpp` over the real `td::Dimensions` and
// `td::MediaAreaCoordinates`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin media_geometry_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/media_geometry_probe.exe <script.txt>
//        ... --check obj_invalid | input_invalid
//
// The narration carries the 64-bit pattern of every double that reaches the
// object, so clamping and normalisation stay exact even where the printed form
// rounds to six decimals.
//
// Rules this side reproduces (docs/facts.md F239):
//   * `get_dimensions` clamps each side to `[0, 65535]` and zeroes **both** when
//     either side is 0;
//   * `MediaAreaCoordinates::init` clamps `x/y/width/height/radius` to
//     `[0, 100]`, clamps `rotation` to `[-360, 360]` and then adds 360 when it
//     is negative, and maps every non-finite double to 0 first;
//   * `is_valid()` is `width > 0 && height > 0` only, and both accessors CHECK it;
//   * the TL constructor drops the incoming flags, and the input getter
//     recomputes them from `radius > 0`;
//   * `operator==` compares each field with `|delta| < 1e-6`.
//
// Wire face (`st`/`p`, F480): `store` writes one `uint32` of flags (bit 0 =
// `radius > 0.0`) and then the six doubles raw — `parse` is the side that
// clamps, so wire -> object -> wire is not the identity. Any flag bit above 0
// is an `END_PARSE_FLAGS` error recorded right after the four flag bytes.

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

use script_tokens::{split_tokens, trim_line};
use tl_binary::{TlReader, TlWriter};

struct Dimensions {
    width: u16,
    height: u16,
}

fn get_dimension(size: i32) -> u16 {
    if size < 0 || size > 65535 {
        // "Wrong image dimension": the object keeps 0.
        return 0;
    }
    size as u16
}

fn get_dimensions(width: i32, height: i32) -> Dimensions {
    let mut result = Dimensions { width: get_dimension(width), height: get_dimension(height) };
    if result.width == 0 || result.height == 0 {
        result.width = 0;
        result.height = 0;
    }
    result
}

fn pixel_count(dimensions: &Dimensions) -> u32 {
    u32::from(dimensions.width) * u32::from(dimensions.height)
}

struct Coordinates {
    x: f64,
    y: f64,
    width: f64,
    height: f64,
    rotation: f64,
    radius: f64,
}

fn fix(value: f64, min_value: f64, max_value: f64) -> f64 {
    if !value.is_finite() {
        return 0.0;
    }
    value.clamp(min_value, max_value)
}

impl Coordinates {
    fn init(x: f64, y: f64, width: f64, height: f64, rotation: f64, radius: f64) -> Coordinates {
        let mut rotation = fix(rotation, -360.0, 360.0);
        if rotation < 0.0 {
            rotation += 360.0;
        }
        Coordinates {
            x: fix(x, 0.0, 100.0),
            y: fix(y, 0.0, 100.0),
            width: fix(width, 0.0, 100.0),
            height: fix(height, 0.0, 100.0),
            rotation,
            radius: fix(radius, 0.0, 100.0),
        }
    }

    /// The constructors that receive a null pointer return before `init`,
    /// leaving every field at zero.
    fn default() -> Coordinates {
        Coordinates { x: 0.0, y: 0.0, width: 0.0, height: 0.0, rotation: 0.0, radius: 0.0 }
    }

    fn is_valid(&self) -> bool {
        self.width > 0.0 && self.height > 0.0
    }

    fn render(&self) -> String {
        format!(
            "AreaPosition[{:.6}, {:.6}, {:.6}, {:.6}, {:.6}, {:.6}]",
            self.x, self.y, self.width, self.height, self.rotation, self.radius
        )
    }

    fn json(&self) -> String {
        format!(
            "{{\"@type\":\"areaPosition\",\"x_percentage\":{:.6},\"y_percentage\":{:.6},\"width_percentage\":{:.6},\"height_percentage\":{:.6},\"rotation_angle\":{:.6},\"corner_radius_percentage\":{:.6}}}",
            self.x, self.y, self.width, self.height, self.rotation, self.radius
        )
    }

    /// `get_input_media_area_coordinates()`: RADIUS_MASK (bit 0) is recomputed
    /// from `radius > 0`, the incoming flags are gone by then.
    fn input_flags(&self) -> i32 {
        if self.radius > 0.0 { 1 } else { 0 }
    }

    /// `operator==`: every field within 1e-6, not exact equality.
    fn equal(&self, other: &Coordinates) -> bool {
        (self.x - other.x).abs() < 1e-6
            && (self.y - other.y).abs() < 1e-6
            && (self.width - other.width).abs() < 1e-6
            && (self.height - other.height).abs() < 1e-6
            && (self.rotation - other.rotation).abs() < 1e-6
            && (self.radius - other.radius).abs() < 1e-6
    }

    /// `MediaAreaCoordinates::store`: `uint32` flags with bit 0 =
    /// `radius_ > 0.0`, then the six fields raw. No clamping here.
    fn store(&self, writer: &mut TlWriter) {
        let mut flags: u32 = 0;
        if self.radius > 0.0 {
            flags |= 1;
        }
        writer.store_uint(flags);
        writer.store_double(self.x);
        writer.store_double(self.y);
        writer.store_double(self.width);
        writer.store_double(self.height);
        writer.store_double(self.rotation);
        if flags & 1 != 0 {
            writer.store_double(self.radius);
        }
    }

    /// `MediaAreaCoordinates::parse`: flags, five doubles, the optional radius,
    /// then `init`. `END_PARSE_FLAGS` rejects every bit above bit 0 and records
    /// the error at the offset right after the flags.
    fn parse(reader: &mut TlReader) -> Coordinates {
        let flags = reader.fetch_uint();
        let has_radius = flags & 1 != 0;
        if flags & !1u32 != 0 {
            reader.set_error();
        }
        let x = reader.fetch_double();
        let y = reader.fetch_double();
        let width = reader.fetch_double();
        let height = reader.fetch_double();
        let rotation = reader.fetch_double();
        let radius = if has_radius { reader.fetch_double() } else { 0.0 };
        Coordinates::init(x, y, width, height, rotation, radius)
    }
}

fn bits(value: f64) -> String {
    format!("{:016x}", value.to_bits())
}

fn hex_bytes(bytes: &[u8]) -> String {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        out.push(DIGITS[(byte >> 4) as usize] as char);
        out.push(DIGITS[(byte & 15) as usize] as char);
    }
    out
}

/// `Location` (`td/telegram/Location.h:80-121`): flags `is_empty`/`has_access_hash`/
/// `has_horizontal_accuracy`, then latitude and longitude, then the optional
/// access hash and accuracy. `parse` calls `G()->add_location_access_hash` when
/// the access-hash flag is set, which has no `Global` here.
#[derive(Clone)]
struct Location {
    is_empty: bool,
    latitude: f64,
    longitude: f64,
    access_hash: i64,
    accuracy: f64,
}

impl Default for Location {
    fn default() -> Self {
        Self { is_empty: true, latitude: 0.0, longitude: 0.0, access_hash: 0, accuracy: 0.0 }
    }
}

impl Location {
    fn store(&self, writer: &mut TlWriter) {
        let mut flags: u32 = 0;
        if self.is_empty {
            flags |= 1;
        }
        if self.access_hash != 0 {
            flags |= 2;
        }
        if self.accuracy > 0.0 {
            flags |= 4;
        }
        writer.store_uint(flags);
        writer.store_double(self.latitude);
        writer.store_double(self.longitude);
        if self.access_hash != 0 {
            writer.store_long(self.access_hash);
        }
        if self.accuracy > 0.0 {
            writer.store_double(self.accuracy);
        }
    }

    fn parse(reader: &mut TlReader) -> Location {
        let flags = reader.fetch_uint();
        let is_empty = flags & 1 != 0;
        let has_access_hash = flags & 2 != 0;
        let has_accuracy = flags & 4 != 0;
        if flags & !7u32 != 0 {
            reader.set_error();
        }
        let latitude = reader.fetch_double();
        let longitude = reader.fetch_double();
        let access_hash = if has_access_hash {
            let value = reader.fetch_long();
            assert!(false, "Location::parse reaches G()->add_location_access_hash");
            value
        } else {
            0
        };
        let accuracy = if has_accuracy { reader.fetch_double() } else { 0.0 };
        Location { is_empty, latitude, longitude, access_hash, accuracy }
    }
}

/// `Venue` (`td/telegram/Venue.h:68-91`): the Location, then four strings, then
/// `type_` — which `parse` reads only from `Version::AddVenueType` (14) on.
struct Venue {
    location: Location,
    title: Vec<u8>,
    address: Vec<u8>,
    provider: Vec<u8>,
    id: Vec<u8>,
    kind: Vec<u8>,
}

impl Default for Venue {
    fn default() -> Self {
        Self {
            location: Location::default(),
            title: Vec::new(),
            address: Vec::new(),
            provider: Vec::new(),
            id: Vec::new(),
            kind: Vec::new(),
        }
    }
}

impl Venue {
    const ADD_VENUE_TYPE: i32 = 14;

    fn store(&self, writer: &mut TlWriter) {
        self.location.store(writer);
        writer.store_string(&self.title);
        writer.store_string(&self.address);
        writer.store_string(&self.provider);
        writer.store_string(&self.id);
        writer.store_string(&self.kind);
    }

    fn parse(reader: &mut TlReader, version: i32) -> Venue {
        let location = Location::parse(reader);
        let title = reader.fetch_string();
        let address = reader.fetch_string();
        let provider = reader.fetch_string();
        let id = reader.fetch_string();
        let kind = if version >= Self::ADD_VENUE_TYPE { reader.fetch_string() } else { Vec::new() };
        Venue { location, title, address, provider, id, kind }
    }
}

/// `MediaArea::GeoPointAddress` (`td/telegram/MediaArea.hpp:16-66`) — note that
/// `is_empty()` looks at the country code **only**.
#[derive(Default)]
struct Address {
    country: Vec<u8>,
    state: Vec<u8>,
    city: Vec<u8>,
    street: Vec<u8>,
}

impl Address {
    fn is_empty(&self) -> bool {
        self.country.is_empty()
    }

    fn store(&self, writer: &mut TlWriter) {
        let mut flags: u32 = 0;
        if !self.country.is_empty() {
            flags |= 1;
        }
        if !self.state.is_empty() {
            flags |= 2;
        }
        if !self.city.is_empty() {
            flags |= 4;
        }
        if !self.street.is_empty() {
            flags |= 8;
        }
        writer.store_uint(flags);
        if !self.country.is_empty() {
            writer.store_string(&self.country);
        }
        if !self.state.is_empty() {
            writer.store_string(&self.state);
        }
        if !self.city.is_empty() {
            writer.store_string(&self.city);
        }
        if !self.street.is_empty() {
            writer.store_string(&self.street);
        }
    }

    fn parse(reader: &mut TlReader) -> Address {
        let flags = reader.fetch_uint();
        let has_country = flags & 1 != 0;
        let has_state = flags & 2 != 0;
        let has_city = flags & 4 != 0;
        let has_street = flags & 8 != 0;
        if flags & !15u32 != 0 {
            reader.set_error();
        }
        Address {
            country: if has_country { reader.fetch_string() } else { Vec::new() },
            state: if has_state { reader.fetch_string() } else { Vec::new() },
            city: if has_city { reader.fetch_string() } else { Vec::new() },
            street: if has_street { reader.fetch_string() } else { Vec::new() },
        }
    }
}

/// `MediaArea` (`td/telegram/MediaArea.hpp:70-166`). Five flag bits, the type
/// `int32`, the coordinates, the per-type payload, then the optional address.
struct MediaArea {
    type_: i32,
    dark: bool,
    flipped: bool,
    old: bool,
    coordinates: Coordinates,
    location: Location,
    address: Address,
    venue: Venue,
    dialog_id: i64,
    message_id: i64,
    input_query_id: i64,
    input_result_id: Vec<u8>,
    reaction: Vec<u8>,
    url: Vec<u8>,
    temperature: f64,
    color: i32,
}

impl MediaArea {
    fn is_valid(&self) -> bool {
        self.type_ != 0
    }

    fn store(&self, writer: &mut TlWriter) {
        let has_input_query_id = self.input_query_id != 0;
        let has_address = !self.address.is_empty();
        // `STORE_FLAG` order: has_input_query_id, is_dark, is_flipped,
        // is_old_message, has_address.
        let mut flags: u32 = 0;
        if has_input_query_id {
            flags |= 1;
        }
        if self.dark {
            flags |= 2;
        }
        if self.flipped {
            flags |= 4;
        }
        if self.old {
            flags |= 8;
        }
        if has_address {
            flags |= 16;
        }
        writer.store_uint(flags);
        writer.store_int(self.type_);
        self.coordinates.store(writer);
        match self.type_ {
            1 => self.location.store(writer),
            2 => {
                self.venue.store(writer);
                if has_input_query_id {
                    writer.store_long(self.input_query_id);
                    writer.store_string(&self.input_result_id);
                }
            }
            3 => {
                assert!(!self.reaction.is_empty(), "ReactionType::store CHECK(!is_empty())");
                writer.store_string(&self.reaction);
            }
            4 => {
                writer.store_long(self.dialog_id);
                writer.store_long(self.message_id);
            }
            5 | 7 => writer.store_string(&self.url),
            6 => {
                writer.store_double(self.temperature);
                writer.store_string(&self.url);
                writer.store_int(self.color);
            }
            _ => panic!("UNREACHABLE(): MediaArea::store with Type::None"),
        }
        if has_address {
            self.address.store(writer);
        }
    }

    fn parse(reader: &mut TlReader, version: i32) -> MediaArea {
        let flags = reader.fetch_uint();
        let has_input_query_id = flags & 1 != 0;
        let dark = flags & 2 != 0;
        let flipped = flags & 4 != 0;
        let old = flags & 8 != 0;
        let has_address = flags & 16 != 0;
        if flags & !31u32 != 0 {
            reader.set_error();
        }
        let type_ = reader.fetch_int();
        let coordinates = Coordinates::parse(reader);
        let mut area = MediaArea {
            type_,
            dark,
            flipped,
            old,
            coordinates,
            location: Location::default(),
            address: Address::default(),
            venue: Venue::default(),
            dialog_id: 0,
            message_id: 0,
            input_query_id: 0,
            input_result_id: Vec::new(),
            reaction: Vec::new(),
            url: Vec::new(),
            temperature: 0.0,
            color: 0,
        };
        match type_ {
            1 => area.location = Location::parse(reader),
            2 => {
                area.venue = Venue::parse(reader, version);
                if has_input_query_id {
                    area.input_query_id = reader.fetch_long();
                    area.input_result_id = reader.fetch_string();
                }
            }
            3 => area.reaction = reader.fetch_string(),
            4 => {
                area.dialog_id = reader.fetch_long();
                area.message_id = reader.fetch_long();
            }
            5 | 7 => area.url = reader.fetch_string(),
            6 => {
                area.temperature = reader.fetch_double();
                area.url = reader.fetch_string();
                area.color = reader.fetch_int();
            }
            _ => reader.set_error(),
        }
        if has_address {
            area.address = Address::parse(reader);
        }
        area
    }
}

fn decode_hex(token: &[u8]) -> Vec<u8> {
    if token == b"-" {
        return Vec::new();
    }
    if token.len() % 2 != 0 {
        eprintln!("odd-length hex token");
        std::process::exit(2);
    }
    let mut out = Vec::with_capacity(token.len() / 2);
    for pair in token.chunks(2) {
        let text = std::str::from_utf8(pair).unwrap();
        out.push(u8::from_str_radix(text, 16).unwrap_or_else(|_| {
            eprintln!("bad hex digit");
            std::process::exit(2);
        }));
    }
    out
}

fn bits_of(values: [f64; 6]) -> String {
    let parts: Vec<String> = values.iter().map(|value| bits(*value)).collect();
    parts.join(" ")
}

/// The C++ prints the **inputs** of the object, not the normalised fields, so
/// the narration shows both the clamped result and what came in.
fn print_coordinates(coordinates: &Coordinates, input: [f64; 6], prefix: &str, out: &mut std::io::Stdout) {
    let _ = writeln!(
        out,
        "{} in=[{}] valid={} print={}",
        prefix,
        bits_of(input),
        coordinates.is_valid() as u8,
        coordinates.render()
    );
    if coordinates.is_valid() {
        let _ = writeln!(out, "  json={}", coordinates.json());
        let _ = writeln!(
            out,
            "  input flags={} bits=[{}]",
            coordinates.input_flags(),
            bits_of([
                coordinates.x,
                coordinates.y,
                coordinates.width,
                coordinates.height,
                coordinates.rotation,
                coordinates.radius
            ])
        );
    }
}

fn parse_double(token: &[u8]) -> f64 {
    match token {
        b"nan" => f64::NAN,
        b"inf" => f64::INFINITY,
        b"-inf" => f64::NEG_INFINITY,
        _ => std::str::from_utf8(token).unwrap().parse().unwrap(),
    }
}

fn parse_int(token: &[u8]) -> i32 {
    std::str::from_utf8(token).unwrap().parse().unwrap()
}

fn parse_i64(token: &[u8]) -> i64 {
    std::str::from_utf8(token).unwrap().parse().unwrap()
}

/// `mas <type> <dark> <flip> <old> <hasaddr> <x> <y> <w> <h> <rot> <r> <payload...>`
/// — the token layout of the oracle's builder.
fn build_media_area(tokens: &[&[u8]]) -> MediaArea {
    let type_ = parse_int(tokens[1]);
    let has_address = tokens[5] == b"1";
    let mut area = MediaArea {
        type_,
        dark: tokens[2] == b"1",
        flipped: tokens[3] == b"1",
        old: tokens[4] == b"1",
        coordinates: Coordinates::default(),
        location: Location::default(),
        address: Address::default(),
        venue: Venue::default(),
        dialog_id: 0,
        message_id: 0,
        input_query_id: 0,
        input_result_id: Vec::new(),
        reaction: Vec::new(),
        url: Vec::new(),
        temperature: 0.0,
        color: 0,
    };
    let mut i = 6;
    area.coordinates = Coordinates::init(
        parse_double(tokens[i]),
        parse_double(tokens[i + 1]),
        parse_double(tokens[i + 2]),
        parse_double(tokens[i + 3]),
        parse_double(tokens[i + 4]),
        parse_double(tokens[i + 5]),
    );
    i += 6;
    match type_ {
        1 => {
            area.location = Location {
                is_empty: false,
                latitude: parse_double(tokens[i]),
                longitude: parse_double(tokens[i + 1]),
                access_hash: 0,
                accuracy: parse_double(tokens[i + 2]),
            };
            i += 3;
        }
        2 => {
            area.venue = Venue {
                location: Location {
                    is_empty: false,
                    latitude: parse_double(tokens[i]),
                    longitude: parse_double(tokens[i + 1]),
                    access_hash: 0,
                    accuracy: parse_double(tokens[i + 2]),
                },
                title: decode_hex(tokens[i + 3]),
                address: decode_hex(tokens[i + 4]),
                provider: decode_hex(tokens[i + 5]),
                id: decode_hex(tokens[i + 6]),
                kind: decode_hex(tokens[i + 7]),
            };
            area.input_query_id = parse_i64(tokens[i + 8]);
            area.input_result_id = decode_hex(tokens[i + 9]);
            i += 10;
        }
        3 => {
            area.reaction = decode_hex(tokens[i]);
            i += 1;
        }
        4 => {
            area.dialog_id = parse_i64(tokens[i]);
            area.message_id = parse_i64(tokens[i + 1]);
            i += 2;
        }
        5 => {
            area.url = decode_hex(tokens[i]);
            i += 1;
        }
        6 => {
            area.temperature = parse_double(tokens[i]);
            area.url = decode_hex(tokens[i + 1]);
            area.color = parse_int(tokens[i + 2]);
            i += 3;
        }
        7 => {
            area.url = decode_hex(tokens[i]);
            i += 1;
        }
        _ => {}
    }
    if has_address {
        area.address = Address {
            country: decode_hex(tokens[i]),
            state: decode_hex(tokens[i + 1]),
            city: decode_hex(tokens[i + 2]),
            street: decode_hex(tokens[i + 3]),
        };
    }
    area
}

fn print_media_area_store(area: &MediaArea, out: &mut std::io::Stdout) {
    let mut writer = TlWriter::new();
    area.store(&mut writer);
    let bytes = writer.into_bytes();
    let _ = writeln!(
        out,
        "mas type={} valid={} len={} bytes={}",
        area.type_,
        area.is_valid() as u8,
        bytes.len(),
        hex_bytes(&bytes)
    );
}

fn print_media_area_parse(tag: &str, wire: &[u8], version: i32, out: &mut std::io::Stdout) {
    let mut reader = TlReader::new(wire);
    let area = MediaArea::parse(&mut reader, version);
    reader.fetch_end();
    let error_pos = match reader.error_pos() {
        Some(pos) => pos as i64,
        None => -1,
    };
    // `store` ends in `UNREACHABLE()` outside [Location, StarGift], so a bad
    // type cannot be re-stored; the column stays `-` instead of aborting.
    let restore = if (1..=7).contains(&area.type_) {
        let mut writer = TlWriter::new();
        area.store(&mut writer);
        hex_bytes(&writer.into_bytes())
    } else {
        "-".to_string()
    };
    let _ = writeln!(
        out,
        "{} ok={} errpos={} left={} valid={} type={} restore={}",
        tag,
        reader.ok() as u8,
        error_pos,
        reader.left_len(),
        area.is_valid() as u8,
        area.type_,
        restore
    );
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let mut out = std::io::stdout();
    if args.len() == 3 && args[1] == "--check" {
        let coordinates = Coordinates::init(10.0, 20.0, 0.0, 40.0, 0.0, 0.0);
        match args[2].as_str() {
            "obj_invalid" => {
                let _ = writeln!(out, "before valid={}", coordinates.is_valid() as u8);
                out.flush().unwrap();
                assert!(coordinates.is_valid(), "get_area_position_object CHECK(is_valid())");
                let _ = writeln!(out, "after={}", coordinates.json());
            }
            "input_invalid" => {
                let _ = writeln!(out, "before valid={}", coordinates.is_valid() as u8);
                out.flush().unwrap();
                assert!(coordinates.is_valid(), "get_input_media_area_coordinates CHECK(is_valid())");
                let _ = writeln!(out, "after flags={}", coordinates.input_flags());
            }
            "ma_none" => {
                // `MediaArea::store` ends in `UNREACHABLE()` for `Type::None`.
                let _ = writeln!(out, "before type=0");
                out.flush().unwrap();
                let area = MediaArea {
                    type_: 0,
                    dark: false,
                    flipped: false,
                    old: false,
                    coordinates: Coordinates::default(),
                    location: Location::default(),
                    address: Address::default(),
                    venue: Venue::default(),
                    dialog_id: 0,
                    message_id: 0,
                    input_query_id: 0,
                    input_result_id: Vec::new(),
                    reaction: Vec::new(),
                    url: Vec::new(),
                    temperature: 0.0,
                    color: 0,
                };
                let mut writer = TlWriter::new();
                area.store(&mut writer);
                let _ = writeln!(out, "after len={}", writer.len());
            }
            "loc_access" => {
                // Location flags bit 1 -> `G()->add_location_access_hash`.
                let _ = writeln!(out, "before");
                out.flush().unwrap();
                let mut wire = vec![0u8; 4];
                wire.extend_from_slice(&1i32.to_le_bytes()); // type = Location
                wire.extend_from_slice(&[0u8; 44]); // coordinates
                wire.extend_from_slice(&2u32.to_le_bytes()); // has_access_hash
                wire.extend_from_slice(&[0u8; 24]); // latitude, longitude, access_hash
                let mut reader = TlReader::new(&wire);
                let _area = MediaArea::parse(&mut reader, i32::MAX);
                let _ = writeln!(out, "after");
            }
            _ => {
                eprintln!("unknown check case");
                std::process::exit(2);
            }
        }
        out.flush().unwrap();
        return;
    }
    if args.len() != 2 {
        eprintln!("usage: media_geometry_probe <script.txt>");
        std::process::exit(2);
    }

    let script = std::fs::read(&args[1]).expect("cannot read script");
    for raw_line in script.split(|c| *c == b'\n') {
        let line = trim_line(raw_line);
        if line.is_empty() || line[0] == b'#' {
            continue;
        }
        let tokens = split_tokens(line);
        match tokens[0] {
            b"dim" => {
                let dimensions = get_dimensions(parse_int(tokens[1]), parse_int(tokens[2]));
                let _ = writeln!(
                    out,
                    "dim w={} h={} px={} print=({}, {})",
                    dimensions.width,
                    dimensions.height,
                    pixel_count(&dimensions),
                    dimensions.width,
                    dimensions.height
                );
            }
            b"dimcmp" => {
                let lhs = get_dimensions(parse_int(tokens[1]), parse_int(tokens[2]));
                let rhs = get_dimensions(parse_int(tokens[3]), parse_int(tokens[4]));
                let equal = lhs.width == rhs.width && lhs.height == rhs.height;
                let _ = writeln!(out, "dimcmp eq={} ne={}", equal as u8, !equal as u8);
            }
            b"area" => {
                let input = [
                    parse_double(tokens[1]),
                    parse_double(tokens[2]),
                    parse_double(tokens[3]),
                    parse_double(tokens[4]),
                    parse_double(tokens[5]),
                    parse_double(tokens[6]),
                ];
                let coordinates =
                    Coordinates::init(input[0], input[1], input[2], input[3], input[4], input[5]);
                print_coordinates(&coordinates, input, "area", &mut out);
            }
            b"tarea" => {
                // The TL constructor ignores the flags; whatever the radius says
                // is recomputed on the way out.
                let _flags = parse_int(tokens[1]);
                let input = [
                    parse_double(tokens[2]),
                    parse_double(tokens[3]),
                    parse_double(tokens[4]),
                    parse_double(tokens[5]),
                    parse_double(tokens[6]),
                    parse_double(tokens[7]),
                ];
                let coordinates =
                    Coordinates::init(input[0], input[1], input[2], input[3], input[4], input[5]);
                print_coordinates(&coordinates, input, "tarea", &mut out);
            }
            b"areanull" => {
                print_coordinates(&Coordinates::default(), [0.0; 6], "areanull", &mut out);
            }
            b"tareanull" => {
                print_coordinates(&Coordinates::default(), [0.0; 6], "tareanull", &mut out);
            }
            b"eq" => {
                let lhs = Coordinates::init(
                    parse_double(tokens[1]),
                    parse_double(tokens[2]),
                    parse_double(tokens[3]),
                    parse_double(tokens[4]),
                    parse_double(tokens[5]),
                    parse_double(tokens[6]),
                );
                let rhs = Coordinates::init(
                    parse_double(tokens[7]),
                    parse_double(tokens[8]),
                    parse_double(tokens[9]),
                    parse_double(tokens[10]),
                    parse_double(tokens[11]),
                    parse_double(tokens[12]),
                );
                let equal = lhs.equal(&rhs);
                let _ = writeln!(out, "eq eq={} ne={}", equal as u8, !equal as u8);
            }
            b"st" => {
                let coordinates = Coordinates::init(
                    parse_double(tokens[1]),
                    parse_double(tokens[2]),
                    parse_double(tokens[3]),
                    parse_double(tokens[4]),
                    parse_double(tokens[5]),
                    parse_double(tokens[6]),
                );
                let mut writer = TlWriter::new();
                coordinates.store(&mut writer);
                let bytes = writer.into_bytes();
                let _ = writeln!(out, "st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"p" => {
                let wire = decode_hex(tokens[1]);
                let mut reader = TlReader::new(&wire);
                let coordinates = Coordinates::parse(&mut reader);
                reader.fetch_end();
                let mut writer = TlWriter::new();
                coordinates.store(&mut writer);
                let restore = writer.into_bytes();
                let error_pos = match reader.error_pos() {
                    Some(pos) => pos as i64,
                    None => -1,
                };
                let _ = writeln!(
                    out,
                    "p ok={} errpos={} left={} valid={} print={} restore={}",
                    reader.ok() as u8,
                    error_pos,
                    reader.left_len(),
                    coordinates.is_valid() as u8,
                    hex_bytes(coordinates.render().as_bytes()),
                    hex_bytes(&restore)
                );
            }
            b"mas" => {
                let area = build_media_area(&tokens);
                print_media_area_store(&area, &mut out);
            }
            b"map" => {
                let wire = decode_hex(tokens[1]);
                print_media_area_parse("map", &wire, i32::MAX, &mut out);
            }
            b"mapold" => {
                let wire = decode_hex(tokens[1]);
                print_media_area_parse("mapold", &wire, Venue::ADD_VENUE_TYPE - 1, &mut out);
            }
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}