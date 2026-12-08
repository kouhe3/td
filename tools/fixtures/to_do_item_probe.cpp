// Oracle for `td::ToDoItem` (`td/telegram/ToDoItem.h:29-31`) and its
// `store`/`parse` templates (`td/telegram/ToDoItem.hpp:17-30`): a zero flag
// word, `id_` (`int32`), then `title_` (`FormattedText`: text string +
// `vector<MessageEntity>`, `td/telegram/MessageEntity.hpp:60-70`). `parse` ends
// with `ToDoItem::validate(0, "parse")` (`ToDoItem.cpp:61-69`):
//   * `remove_unallowed_quote_user_entities(title_, true, true)`
//     (`MessageEntity.cpp:4994-4998`) keeps the entity types that are
//     `is_allowed_quote_entity_type` (Bold/Italic/Underline/Strikethrough/
//     Spoiler/CustomEmoji/FormattedDate) OR `is_found_entity_type(_, true, true)`
//     (Mention/Hashtag/Url/EmailAddress/Cashtag/PhoneNumber/BankCardNumber/
//     TonAddress), dropping the rest;
//   * `check_utf8(title_.text)` (`utf8.cpp:91-110`) -- if the text is not
//     strictly valid UTF-8 the whole title is cleared, entities and all.
// No `Td`, no actor. Nothing CHECKs: a nonzero flag word only calls
// `parser.set_error` and parsing continues on zeros, so the object stays
// well-formed (empty) and still re-stores.
//
// Commands (blank lines and '#' comments skipped):
//   st <id> <text-hex> <entity-spec>
//   p <wire-hex>
//
// `<text-hex>` is `-` (empty) or a bare even-length hex string. `<entity-spec>`
// is `-` (no entities) or a comma list; each element is
// `<type>:<offset>:<length>` plus the type's own trailing fields, in `store`
// order:
//   PreCode(9)/TextUrl(10)  :<argument-hex>   (`-` = empty)
//   MentionName(11)         :<user_id>
//   MediaTimestamp(18)      :<media_timestamp>
//   CustomEmoji(20)         :<custom_emoji_id>
//   FormattedDate(22)       :<date>:<date_flags>
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> id=<n> text=<hex|null> ents=<spec|null> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/to_do_item_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/to_do_item_probe.exe

#include "td/telegram/ToDoItem.h"
#include "td/telegram/ToDoItem.hpp"

#include "td/telegram/MessageEntity.h"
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
// through the title's `MessageEntity` conditional field) takes the 8-byte
// branch.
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

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: to_do_item_probe <script.txt>\n");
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
      td::ToDoItem item;
      item.id_ = parse_i32(tokens[1]);
      item.title_.text = decode_hex(tokens[2]);
      item.title_.entities = parse_entities(tokens[3]);
      auto bytes = td::serialize(item);
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      auto raw = decode_hex(tokens[1]);
      VersionedParser parser{Slice(raw)};
      td::ToDoItem item;
      td::parse(item, parser);
      parser.fetch_end();
      long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
      auto restore = td::serialize(item);
      std::printf("p ok=%d errpos=%lld left=%zu id=%d text=%s ents=%s restore=%s\n",
                  static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(), item.id_,
                  render_text(item.title_.text).c_str(), format_entities(item.title_.entities).c_str(),
                  hex_bytes(restore).c_str());
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}