// (Unofficial) Rust side of the `business_chat_link` lane; the oracle is
// `tools/fixtures/business_chat_link_probe.cpp` over the real
// `td/telegram/BusinessChatLink.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin business_chat_link_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/business_chat_link_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../telegram_formatted_text.rs"]
mod telegram_formatted_text;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_business_chat_link.rs"]
mod telegram_business_chat_link;

use script_tokens::{hex_digit, split_tokens, trim_line};
use telegram_business_chat_link::{BusinessChatLink, BusinessChatLinks};
use telegram_formatted_text::{Entity, EntityType};

fn render_hex(data: &[u8]) -> String {
    if data.is_empty() {
        return "-".to_string();
    }
    let mut out = String::with_capacity(data.len() * 2);
    for byte in data {
        out.push_str(&format!("{:02x}", byte));
    }
    out
}

fn decode_hex(token: &[u8]) -> Vec<u8> {
    if token == b"-" {
        return Vec::new();
    }
    if token.len() % 2 != 0 {
        eprintln!("odd-length hex token");
        std::process::exit(2);
    }
    let mut result = Vec::with_capacity(token.len() / 2);
    for pair in token.chunks(2) {
        let hi = match hex_digit(pair[0]) {
            Some(value) => value,
            None => {
                eprintln!("bad hex digit");
                std::process::exit(2);
            }
        };
        let lo = match hex_digit(pair[1]) {
            Some(value) => value,
            None => {
                eprintln!("bad hex digit");
                std::process::exit(2);
            }
        };
        result.push((hi << 4) | lo);
    }
    result
}

fn parse_i32(token: &[u8]) -> i32 {
    // strtoll + a narrowing cast, like the C++ probe
    std::str::from_utf8(token).unwrap().parse::<i64>().unwrap() as i32
}

fn make_entity(spec: &[u8]) -> Entity {
    let parts = script_tokens::split(spec, b':');
    if parts.len() != 3 {
        eprintln!("bad entity spec");
        std::process::exit(2);
    }
    let type_ = match parts[0] {
        b"bold" => EntityType::Bold,
        b"italic" => EntityType::Italic,
        b"underline" => EntityType::Underline,
        b"strikethrough" => EntityType::Strikethrough,
        b"spoiler" => EntityType::Spoiler,
        b"code" => EntityType::Code,
        _ => {
            eprintln!("bad entity kind");
            std::process::exit(2);
        }
    };
    Entity { type_, offset: parse_i32(parts[1]), length: parse_i32(parts[2]) }
}

fn parse_entities(token: &[u8]) -> Vec<Entity> {
    if token == b"-" {
        return Vec::new();
    }
    if token.last() == Some(&b',') {
        eprintln!("bad entity spec");
        std::process::exit(2);
    }
    script_tokens::split(token, b',').into_iter().map(make_entity).collect()
}

/// The `td_api::textEntityType*` class ids the object getter maps the six
/// grammar kinds to.
fn text_entity_type_id(type_: EntityType) -> i32 {
    match type_ {
        EntityType::Bold => -1128210000,
        EntityType::Italic => -118253987,
        EntityType::Underline => 792317842,
        EntityType::Strikethrough => 961529082,
        EntityType::Spoiler => 544019899,
        EntityType::Code => -974534326,
    }
}

fn render_entity_types(entities: &[Entity]) -> String {
    if entities.is_empty() {
        return "-".to_string();
    }
    let mut out = String::new();
    for entity in entities {
        if !out.is_empty() {
            out.push(',');
        }
        out.push_str(&format!(
            "{}:{}:{}",
            text_entity_type_id(entity.type_),
            entity.offset,
            entity.length
        ));
    }
    out
}

fn make_link(link: &[u8], text: &[u8], entities: &[u8], title: &[u8], view_count: i32) -> BusinessChatLink {
    BusinessChatLink::from_wire(
        decode_hex(link),
        &decode_hex(text),
        parse_entities(entities),
        decode_hex(title),
        view_count,
    )
}

fn print_link(link: &BusinessChatLink) {
    let object = link.get_business_chat_link_object();
    println!(
        "link valid={} print={} obj={} olink={} otext={} oent={} otypes={} otitle={} oviews={}",
        link.is_valid() as i32,
        render_hex(&link.print_bytes()),
        object.get_id(),
        render_hex(&object.link),
        render_hex(&object.text.text),
        object.text.entities.len(),
        render_entity_types(&object.text.entities),
        render_hex(&object.title),
        object.view_count
    );
}

/// One `<l>;<t>;<e>;<ti>;<v>` spec.
fn link_from_spec(spec: &[u8]) -> BusinessChatLink {
    let parts: Vec<&[u8]> = script_tokens::split(spec, b';');
    if parts.len() != 5 {
        eprintln!("link spec needs 5 semicolon parts");
        std::process::exit(2);
    }
    make_link(parts[0], parts[1], parts[2], parts[3], parse_i32(parts[4]))
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: business_chat_link_probe <script.txt>");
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
            b"link" => {
                if tokens.len() != 6 {
                    eprintln!("bad link command");
                    std::process::exit(2);
                }
                let link = make_link(tokens[1], tokens[2], tokens[3], tokens[4], parse_i32(tokens[5]));
                print_link(&link);
            }
            b"links" => {
                if tokens.len() != 2 {
                    eprintln!("bad links command");
                    std::process::exit(2);
                }
                let items: Vec<BusinessChatLink> =
                    script_tokens::split(tokens[1], b',').into_iter().map(link_from_spec).collect();
                let links = BusinessChatLinks::from_wire(items);
                let objects = links.get_business_chat_links_object();
                let olinks: Vec<String> = objects.iter().map(|object| render_hex(&object.link)).collect();
                println!(
                    "links print={} objn={} olinks={}",
                    render_hex(&links.print_bytes()),
                    objects.len(),
                    if olinks.is_empty() { "-".to_string() } else { olinks.join(",") }
                );
            }
            b"linksnull" => {
                let links = BusinessChatLinks::from_wire(Vec::new());
                let objects = links.get_business_chat_links_object();
                println!("linksnull print={} objn={}", render_hex(&links.print_bytes()), objects.len());
            }
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }
}