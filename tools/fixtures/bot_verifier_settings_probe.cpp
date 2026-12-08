// Oracle for `td::BotVerifierSettings` (`td/telegram/BotVerifierSettings.hpp:16-58`)
// limited to its `store`/`parse` templates, plus the `MessageEntity` payload it
// carries (`td/telegram/MessageEntity.hpp:15-73`). No `Td`, no actor.
//
// Wire layout:
//   uint32 flags — bit 0 `has_description` (`!description_.text.empty()`),
//   bit 1 `can_modify_custom_description_` (copied), bit 2
//   `has_description_entities` (`!description_.entities.empty()`) — then the
//   `CustomEmojiId` icon (a bare `int64`, never validated), the company string,
//   the optional description text (string) and the optional
//   `vector<MessageEntity>`. The fields are written directly, so the
//   `FormattedText` pair — and its `remove_empty_entities` — never runs here.
//   No CHECK.
//
// Commands:
//   st <icon> <company-hex> <can-modify> <text-hex> <entities>
//   p <wire-hex>
//
// `<company-hex>`/`<text-hex>` are hex or `-` for the empty string.
// `<can-modify>` is `0`/`1`. `<entities>` is `-` or
// `type,offset,length[,extra[,extra2]]` items separated by `;`; `extra` is a hex
// string for `PreCode`/`TextUrl`, an int64 for `MentionName`/`CustomEmoji`, an
// int32 for `MediaTimestamp`, and `date` for `FormattedDate` (`extra2` =
// date_flags). The parser reports `version = Next - 1`, so `MentionName` reads
// an `int64`.
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/bot_verifier_settings_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/bot_verifier_settings_probe.exe

#include "td/telegram/BotVerifierSettings.h"
#include "td/telegram/BotVerifierSettings.hpp"
#include "td/telegram/MessageEntity.h"
#include "td/telegram/MessageEntity.hpp"
#include "td/telegram/Version.h"

#include "td/utils/Slice.h"
#include "td/utils/common.h"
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

// `MessageEntity` carries a `UserId`, whose `parse` reads `parser.version()`.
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

td::int32 parse_int(Slice token) {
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

vector<Slice> split_on(Slice text, char separator) {
  vector<Slice> parts;
  while (true) {
    size_t index = 0;
    while (index < text.size() && text[index] != separator) {
      index++;
    }
    parts.push_back(text.substr(0, index));
    if (index == text.size()) {
      return parts;
    }
    text.remove_prefix(index + 1);
  }
}

td::MessageEntity make_entity(Slice token) {
  auto parts = split_on(token, ',');
  if (parts.size() < 3) {
    std::fprintf(stderr, "bad entity token\n");
    std::exit(2);
  }
  td::MessageEntity entity;
  entity.type = static_cast<td::MessageEntity::Type>(parse_int(parts[0]));
  entity.offset = parse_int(parts[1]);
  entity.length = parse_int(parts[2]);
  auto extra = parts.size() > 3 ? parts[3] : Slice("-");
  switch (entity.type) {
    case td::MessageEntity::Type::PreCode:
    case td::MessageEntity::Type::TextUrl:
      entity.argument = decode_hex(extra);
      break;
    case td::MessageEntity::Type::MentionName:
      entity.user_id = td::UserId(static_cast<td::int64>(parse_i64(extra)));
      break;
    case td::MessageEntity::Type::MediaTimestamp:
      entity.media_timestamp = parse_int(extra);
      break;
    case td::MessageEntity::Type::CustomEmoji:
      entity.custom_emoji_id = td::CustomEmojiId(parse_i64(extra));
      break;
    case td::MessageEntity::Type::FormattedDate:
      entity.date.date_ = parse_int(extra);
      entity.date.date_flags_ = parse_int(parts.size() > 4 ? parts[4] : Slice("0"));
      break;
    default:
      break;
  }
  return entity;
}

td::BotVerifierSettings build(const vector<Slice> &tokens) {
  if (tokens.size() != 6) {
    std::fprintf(stderr, "st wants 5 arguments, got %zu\n", tokens.size() - 1);
    std::exit(2);
  }
  td::BotVerifierSettings settings;
  settings.icon_ = td::CustomEmojiId(parse_i64(tokens[1]));
  settings.company_ = decode_hex(tokens[2]);
  settings.can_modify_custom_description_ = tokens[3] == Slice("1");
  settings.description_.text = decode_hex(tokens[4]);
  if (tokens[5] != "-") {
    for (auto part : split_on(tokens[5], ';')) {
      settings.description_.entities.push_back(make_entity(part));
    }
  }
  return settings;
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: bot_verifier_settings_probe <script.txt>\n");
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
      auto settings = build(tokens);
      auto bytes = td::serialize(settings);
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      auto raw = decode_hex(tokens[1]);
      VersionedParser parser{Slice(raw)};
      td::BotVerifierSettings settings;
      td::parse(settings, parser);
      parser.fetch_end();
      long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
      auto restore = td::serialize(settings);
      std::printf("p ok=%d errpos=%lld left=%zu restore=%s\n", static_cast<int>(parser.get_error() == nullptr),
                  error_pos, parser.get_left_len(), hex_bytes(restore).c_str());
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}