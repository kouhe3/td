// Oracle for `td::EmojiGroupList` (`td/telegram/EmojiGroup.hpp:51-63`) plus its
// nested `td::EmojiGroup` (same file, `:14-49`), limited to their `store`/`parse`
// templates. No `Td`, no actor.
//
// Wire layout:
//   `EmojiGroupList`: `used_language_codes_` (string), `hash_` (`int32`) and
//   `vector<EmojiGroup>` (`int32` count + each group); `next_reload_time_` never
//   reaches the wire.
//   `EmojiGroup`: a `uint32` of three flags — bit 0 `is_greeting_`, bit 1
//   `is_premium_` (copied), bit 2 `has_emojis` (`!emojis_.empty()`) — then the
//   title string, the `CustomEmojiId` icon (a bare `int64`) and the optional
//   `vector<string>` of emojis.
//   `parse` has a **version split**: below `Version::SupportMoreEmojiGroups`
//   (ordinal 53) it reads no flag word at all and assumes `has_emojis = true`,
//   while `store` always writes the flags. No CHECK.
//
// Commands:
//   st <langs-hex> <hash> <group-count> [<title-hex> <icon> <emoji-count> <e>...]...
//   p <wire-hex>                     parser version = Next - 1 (62)
//   pv <version> <wire-hex>          parser version = <version>
//
// `-` is the empty string. Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> restore=<hex>
//   pv v=<version> ok=<0|1> errpos=<n> left=<n> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/emoji_group_list_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/emoji_group_list_probe.exe

#include "td/telegram/EmojiGroup.h"
#include "td/telegram/EmojiGroup.hpp"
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

struct VersionedParser : td::TlParser {
  VersionedParser(Slice slice, td::int32 version) : td::TlParser(slice), version_(version) {
  }
  td::int32 version() const {
    return version_;
  }
  td::int32 version_;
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

td::EmojiGroupList build(const vector<Slice> &tokens) {
  if (tokens.size() < 4) {
    std::fprintf(stderr, "st wants at least 3 arguments\n");
    std::exit(2);
  }
  td::EmojiGroupList list;
  list.used_language_codes_ = decode_hex(tokens[1]);
  list.hash_ = parse_int(tokens[2]);
  auto count = parse_i64(tokens[3]);
  if (count < 0) {
    std::fprintf(stderr, "bad group count\n");
    std::exit(2);
  }
  size_t index = 4;
  for (td::int64 i = 0; i < count; i++) {
    if (index + 3 > tokens.size()) {
      std::fprintf(stderr, "truncated group\n");
      std::exit(2);
    }
    td::EmojiGroup group;
    group.title_ = decode_hex(tokens[index]);
    group.icon_custom_emoji_id_ = td::CustomEmojiId(parse_i64(tokens[index + 1]));
    auto emoji_count = parse_i64(tokens[index + 2]);
    if (emoji_count < 0 || index + 3 + static_cast<size_t>(emoji_count) > tokens.size()) {
      std::fprintf(stderr, "bad emoji count\n");
      std::exit(2);
    }
    index += 3;
    for (td::int64 j = 0; j < emoji_count; j++) {
      group.emojis_.push_back(decode_hex(tokens[index]));
      index++;
    }
    list.emoji_groups_.push_back(std::move(group));
  }
  if (index != tokens.size()) {
    std::fprintf(stderr, "trailing st arguments\n");
    std::exit(2);
  }
  return list;
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: emoji_group_list_probe <script.txt>\n");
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
      auto list = build(tokens);
      auto bytes = td::serialize(list);
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p" || command == "pv") {
      td::int32 version = static_cast<td::int32>(td::Version::Next) - 1;
      size_t raw_index = 1;
      if (command == "pv") {
        version = parse_int(tokens[1]);
        raw_index = 2;
      }
      auto raw = decode_hex(tokens[raw_index]);
      VersionedParser parser{Slice(raw), version};
      td::EmojiGroupList list;
      td::parse(list, parser);
      parser.fetch_end();
      long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
      auto restore = td::serialize(list);
      if (command == "pv") {
        std::printf("pv v=%d ", static_cast<int>(version));
      } else {
        std::printf("p ");
      }
      std::printf("ok=%d errpos=%lld left=%zu restore=%s\n", static_cast<int>(parser.get_error() == nullptr),
                  error_pos, parser.get_left_len(), hex_bytes(restore).c_str());
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}