// Oracle for `td::FormattedText` (`td/telegram/MessageEntity.h:132-144`) and
// its `store`/`parse` templates (`td/telegram/MessageEntity.hpp:17-70`): the
// `MessageEntity`/`MessageEntity` wire plus `remove_empty_entities`
// (`td/telegram/MessageEntity.cpp:1484-1505`). No `Td`, no actor.
//
// Wire layout:
//   `text` (`td::store(string)`: length prefix + bytes + padding) then
//   `store(vector<MessageEntity>)` (an `int32` count and the elements). A
//   `MessageEntity` is `type`/`offset`/`length` (`int32` each) followed by the
//   type's own field, in `store` order:
//     PreCode(9)/TextUrl(10) -> `argument` (string)
//     MentionName(11)        -> `user_id` (int64)
//     MediaTimestamp(18)     -> `media_timestamp` (int32)
//     CustomEmoji(20)        -> `custom_emoji_id` (int64)
//     FormattedDate(22)      -> `FormattedDate` (int32 date + int32 flags)
//   `td::parse(enum)` is a raw `static_cast`, so any other `int32` type value
//   is accepted and reads no extra field. `parse(vector)` reads the count as
//   `uint32` and refuses it when the remaining byte count is smaller.
//   `FormattedText::parse` then runs `remove_empty_entities`: drop
//   `length <= 0`, a `TextUrl` with an empty `argument`, a `MentionName` whose
//   `user_id` is not `0 < id <= MAX_USER_ID`, a `CustomEmoji` with id `0`, and a
//   `FormattedDate` with `date <= 0`; an unknown type with positive length stays.
//
// Commands (blank lines and '#' comments skipped):
//   st <text-hex> <entity-spec>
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
//   p ok=<0|1> errpos=<n> left=<n> text=<hex|-|> ents=<spec|-> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/formatted_text_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/formatted_text_probe.exe

#include "td/telegram/MessageEntity.h"
#include "td/telegram/MessageEntity.hpp"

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

// The probe parser reports the last version before `Next`, which is
// `>= Version::Support64BitIds` (32), so `UserId::parse` takes the 8-byte
// branch. `FormattedText::parse`/`MessageEntity::parse` themselves never read
// the version, but `UserId` does.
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
    std::fprintf(stderr, "usage: formatted_text_probe <script.txt>\n");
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
      td::FormattedText value;
      value.text = decode_hex(tokens[1]);
      value.entities = parse_entities(tokens[2]);
      auto bytes = td::serialize(value);
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      auto raw = decode_hex(tokens[1]);
      VersionedParser parser{Slice(raw)};
      td::FormattedText value;
      td::parse(value, parser);
      parser.fetch_end();
      long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
      auto restore = td::serialize(value);
      std::printf("p ok=%d errpos=%lld left=%zu text=%s ents=%s restore=%s\n",
                  static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
                  render_text(value.text).c_str(), format_entities(value.entities).c_str(),
                  hex_bytes(restore).c_str());
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}