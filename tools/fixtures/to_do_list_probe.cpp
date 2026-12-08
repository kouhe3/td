// Oracle for `td::ToDoList` (`td/telegram/ToDoList.h:29-32`) and its
// `store`/`parse` templates (`td/telegram/ToDoList.hpp:17-31`): a two-bit flag
// word (`others_can_append_` bit 0, `others_can_complete_` bit 1), `title_`
// (`FormattedText`: text string + `vector<MessageEntity>`), then `items_`
// (`vector<ToDoItem>` -- each item's own `store`: a zero flag word, its `id_`,
// its `title_`). `parse` ends with `ToDoList::validate("parse ToDoList")`
// (`ToDoList.cpp:97-104`):
//   * `remove_unallowed_quote_entities(title_)` (`MessageEntity.cpp:4990-4992`)
//     keeps ONLY `is_allowed_quote_entity_type` (Bold/Italic/Underline/
//     Strikethrough/Spoiler/CustomEmoji/FormattedDate) -- "found" kinds like
//     Mention/Url are dropped from the list title, and the list title is NOT
//     UTF-8-checked;
//   * every item's `ToDoItem::validate(0, "parse ToDoList")` runs again
//     (idempotent), keeping allowed-quote OR found kinds and clearing an item
//     whose title text is not valid UTF-8.
// No `Td`, no actor. Nothing CHECKs.
//
// Commands (blank lines and '#' comments skipped):
//   st <flags> <title-text-hex> <title-entity-spec> <items>
//   p <wire-hex>
//
// `<flags>` is a decimal int; bit0 = others_can_append, bit1 = others_can_complete.
// `<title-text-hex>` is `-` (empty) or a bare even-length hex string. An entity
// spec is `-` or a comma list of `<type>:<offset>:<length>[:extra]` (`extra` per
// type: PreCode/TextUrl `:<argument-hex>`; MentionName `:<user_id>`;
// MediaTimestamp `:<media_timestamp>`; CustomEmoji `:<custom_emoji_id>`;
// FormattedDate `:<date>:<date_flags>`). `<items>` is `-` (empty) or
// `;`-separated items; each item is `<id>|<item-text>|<item-ents>`.
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> append=<0|1> complete=<0|1> text=<hex|null>
//     tents=<spec|null> items=<spec|null> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/to_do_list_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/to_do_list_probe.exe

#include "td/telegram/ToDoList.h"
#include "td/telegram/ToDoList.hpp"

#include "td/telegram/MessageEntity.h"
#include "td/telegram/ToDoItem.h"
#include "td/telegram/Version.h"

#include "td/utils/Slice.h"
#include "td/utils/common.h"
#include "td/utils/misc.h"
#include "td/utils/tl_helpers.h"
#include "td/utils/tl_parsers.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <string>
#include <vector>

namespace {

using td::Slice;
using td::string;
using td::vector;

// `Next - 1` is `>= Version::Support64BitIds` (32), so `UserId::parse` (reached
// through an item's `MessageEntity` conditional field) takes the 8-byte branch.
struct VersionedParser : td::TlParser {
  using td::TlParser::TlParser;
  td::int32 version() const {
    return static_cast<td::int32>(td::Version::Next) - 1;
  }
};

string read_all(const char *path) {
  std::ifstream in(path, std::ios::binary);
  if (!in) {
    std::fprintf(stderr, "cannot open %s\n", path);
    std::exit(2);
  }
  return string(std::string((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>()));
}

vector<Slice> split_tokens(Slice line) {
  vector<Slice> tokens;
  while (!line.empty()) {
    while (!line.empty() && line[0] == ' ') {
      line.remove_prefix(1);
    }
    if (line.empty()) {
      break;
    }
    size_t i = 0;
    while (i < line.size() && line[i] != ' ') {
      i++;
    }
    tokens.push_back(line.substr(0, i));
    line.remove_prefix(i);
  }
  return tokens;
}

Slice trim_line(Slice line) {
  while (!line.empty() && (line.back() == '\r' || line.back() == ' ' || line.back() == '\t')) {
    line.remove_suffix(1);
  }
  while (!line.empty() && (line[0] == ' ' || line[0] == '\t')) {
    line.remove_prefix(1);
  }
  return line;
}

vector<Slice> split(Slice line, char sep) {
  vector<Slice> out;
  if (line.empty()) {
    return out;
  }
  while (true) {
    size_t i = 0;
    while (i < line.size() && line[i] != sep) {
      i++;
    }
    out.push_back(line.substr(0, i));
    if (i == line.size()) {
      break;
    }
    line.remove_prefix(i + 1);
  }
  return out;
}

td::int64 parse_i64(Slice token) {
  std::string text = token.str();
  char *end = nullptr;
  long long value = std::strtoll(text.c_str(), &end, 10);
  if (end == text.c_str() || *end != '\0') {
    std::fprintf(stderr, "bad integer token\n");
    std::exit(2);
  }
  return static_cast<td::int64>(value);
}

td::int32 parse_i32(Slice token) {
  return static_cast<td::int32>(parse_i64(token));
}

string hex_bytes(const string &bytes) {
  static const char *digits = "0123456789abcdef";
  string result;
  result.reserve(bytes.size() * 2);
  for (auto byte : bytes) {
    auto value = static_cast<unsigned char>(byte);
    result.push_back(digits[value >> 4]);
    result.push_back(digits[value & 15]);
  }
  return result;
}

string decode_hex(Slice token) {
  if (token == "-") {
    return string();
  }
  if (token.size() % 2 != 0) {
    std::fprintf(stderr, "odd-length hex token\n");
    std::exit(2);
  }
  string result;
  result.reserve(token.size() / 2);
  for (size_t i = 0; i < token.size(); i += 2) {
    auto digit = [](char c) -> int {
      if (c >= '0' && c <= '9') {
        return c - '0';
      }
      if (c >= 'a' && c <= 'f') {
        return c - 'a' + 10;
      }
      std::fprintf(stderr, "bad hex digit\n");
      std::exit(2);
    };
    result.push_back(static_cast<char>((digit(token[i]) << 4) | digit(token[i + 1])));
  }
  return result;
}

string render_text(const string &bytes) {
  return bytes.empty() ? string("-") : hex_bytes(bytes);
}

td::MessageEntity parse_entity(Slice token) {
  auto parts = split(token, ':');
  td::MessageEntity entity;
  entity.type = static_cast<td::MessageEntity::Type>(parse_i32(parts[0]));
  entity.offset = parse_i32(parts[1]);
  entity.length = parse_i32(parts[2]);
  auto type = entity.type;
  if (type == td::MessageEntity::Type::PreCode || type == td::MessageEntity::Type::TextUrl) {
    entity.argument = decode_hex(parts[3]);
  } else if (type == td::MessageEntity::Type::MentionName) {
    entity.user_id = td::UserId(parse_i64(parts[3]));
  } else if (type == td::MessageEntity::Type::MediaTimestamp) {
    entity.media_timestamp = parse_i32(parts[3]);
  } else if (type == td::MessageEntity::Type::CustomEmoji) {
    entity.custom_emoji_id = td::CustomEmojiId(parse_i64(parts[3]));
  } else if (type == td::MessageEntity::Type::FormattedDate) {
    entity.date = td::FormattedDate(parse_i32(parts[3]), parse_i32(parts[4]));
  }
  return entity;
}

vector<td::MessageEntity> parse_entities(Slice token) {
  vector<td::MessageEntity> entities;
  if (token == "-") {
    return entities;
  }
  for (auto part : split(token, ',')) {
    entities.push_back(parse_entity(part));
  }
  return entities;
}

string format_entity(const td::MessageEntity &entity) {
  auto type = static_cast<td::int32>(entity.type);
  string out = PSTRING() << type << ':' << entity.offset << ':' << entity.length;
  if (entity.type == td::MessageEntity::Type::PreCode || entity.type == td::MessageEntity::Type::TextUrl) {
    out.push_back(':');
    out += entity.argument.empty() ? string("-") : hex_bytes(entity.argument);
  } else if (entity.type == td::MessageEntity::Type::MentionName) {
    out += PSTRING() << ':' << entity.user_id.get();
  } else if (entity.type == td::MessageEntity::Type::MediaTimestamp) {
    out += PSTRING() << ':' << entity.media_timestamp;
  } else if (entity.type == td::MessageEntity::Type::CustomEmoji) {
    out += PSTRING() << ':' << entity.custom_emoji_id.get();
  } else if (entity.type == td::MessageEntity::Type::FormattedDate) {
    out += PSTRING() << ':' << entity.date.date_ << ':' << entity.date.date_flags_;
  }
  return out;
}

string format_entities(const vector<td::MessageEntity> &entities) {
  if (entities.empty()) {
    return string("-");
  }
  string out;
  bool first = true;
  for (auto &entity : entities) {
    if (!first) {
      out.push_back(',');
    }
    first = false;
    out += format_entity(entity);
  }
  return out;
}

td::ToDoItem parse_item(Slice token) {
  auto parts = split(token, '|');
  td::ToDoItem item;
  item.id_ = parse_i32(parts[0]);
  item.title_.text = decode_hex(parts[1]);
  item.title_.entities = parse_entities(parts[2]);
  return item;
}

vector<td::ToDoItem> parse_items(Slice token) {
  vector<td::ToDoItem> items;
  if (token == "-") {
    return items;
  }
  for (auto part : split(token, ';')) {
    items.push_back(parse_item(part));
  }
  return items;
}

string format_items(const vector<td::ToDoItem> &items) {
  if (items.empty()) {
    return string("-");
  }
  string out;
  bool first = true;
  for (auto &item : items) {
    if (!first) {
      out.push_back(';');
    }
    first = false;
    out += PSTRING() << item.id_ << '|' << render_text(item.title_.text) << '|' << format_entities(item.title_.entities);
  }
  return out;
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: to_do_list_probe <script.txt>\n");
    return 2;
  }
  auto script = read_all(argv[1]);
  for (auto raw_line : td::full_split(Slice(script), '\n')) {
    auto line = trim_line(raw_line);
    if (line.empty() || line[0] == '#') {
      continue;
    }
    auto tokens = split_tokens(line);
    auto command = tokens[0];
    if (command == "st") {
      auto flags = static_cast<td::uint32>(parse_i32(tokens[1]));
      td::ToDoList list;
      list.others_can_append_ = (flags & 1) != 0;
      list.others_can_complete_ = (flags & 2) != 0;
      list.title_.text = decode_hex(tokens[2]);
      list.title_.entities = parse_entities(tokens[3]);
      list.items_ = parse_items(tokens[4]);
      auto bytes = td::serialize(list);
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      auto raw = decode_hex(tokens[1]);
      VersionedParser parser{Slice(raw)};
      td::ToDoList list;
      td::parse(list, parser);
      parser.fetch_end();
      long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
      auto restore = td::serialize(list);
      std::printf(
          "p ok=%d errpos=%lld left=%zu append=%d complete=%d text=%s tents=%s items=%s restore=%s\n",
          static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
          static_cast<int>(list.others_can_append_), static_cast<int>(list.others_can_complete_),
          render_text(list.title_.text).c_str(), format_entities(list.title_.entities).c_str(),
          format_items(list.items_).c_str(), hex_bytes(restore).c_str());
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}