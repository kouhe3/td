// Oracle for `td::ForumTopicInfo` (`td/telegram/ForumTopicInfo.hpp:15-53`) and
// its nested `td::ForumTopicIcon` (`td/telegram/ForumTopicIcon.hpp:14-41`),
// limited to their `store`/`parse` templates, driven by a script. No `Td`, no actor.
//
// Wire layout:
//   `ForumTopicInfo`: `uint32` of four copied flags (is_outgoing, is_closed,
//   is_hidden, is_title_missing), then dialog id (`int64`), forum topic id
//   (`int32`), title (string), the icon (see below), creation date (`int32`)
//   and creator dialog id (`int64`).
//   `ForumTopicIcon`: `uint32` of one flag (has_custom_emoji_id =
//   `CustomEmojiId::is_valid()`, i.e. `!= 0`), then the color (`int32`; the
//   object default is `0x6FB9F0`, but `parse` always overwrites it) and the
//   optional custom emoji id (`int64`).
//   There is no CHECK in either pair.
//
// Commands:
//   st <outgoing> <closed> <hidden> <missing> <dialog> <topic> <title-hex> <icon-color> <icon-emoji> <date> <creator>
//   p <wire-hex>
//
// The four leading booleans are 0/1, the ids are raw int64 (the forum topic id
// is int32), `<title-hex>` is `-` for an empty title, and `<icon-color>` is `-`
// to keep the icon's default (`0x6FB9F0`) instead of overwriting it.
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/forum_topic_info_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/forum_topic_info_probe.exe

#include "td/telegram/ForumTopicIcon.h"
#include "td/telegram/ForumTopicIcon.hpp"
#include "td/telegram/ForumTopicInfo.h"
#include "td/telegram/ForumTopicInfo.hpp"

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

td::ForumTopicInfo build(const vector<Slice> &tokens) {
  if (tokens.size() != 12) {
    std::fprintf(stderr, "st wants 11 arguments, got %zu\n", tokens.size() - 1);
    std::exit(2);
  }
  td::ForumTopicInfo info;
  info.is_outgoing_ = parse_int(tokens[1]) != 0;
  info.is_closed_ = parse_int(tokens[2]) != 0;
  info.is_hidden_ = parse_int(tokens[3]) != 0;
  info.is_title_missing_ = parse_int(tokens[4]) != 0;
  info.dialog_id_ = td::DialogId(parse_i64(tokens[5]));
  info.forum_topic_id_ = td::ForumTopicId(parse_int(tokens[6]));
  info.title_ = decode_hex(tokens[7]);
  if (tokens[8] != "-") {
    info.icon_.color_ = parse_int(tokens[8]);
  }
  info.icon_.custom_emoji_id_ = td::CustomEmojiId(parse_i64(tokens[9]));
  info.creation_date_ = parse_int(tokens[10]);
  info.creator_dialog_id_ = td::DialogId(parse_i64(tokens[11]));
  return info;
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: forum_topic_info_probe <script.txt>\n");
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
      auto info = build(tokens);
      auto bytes = td::serialize(info);
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      auto raw = decode_hex(tokens[1]);
      td::TlParser parser{raw};
      td::ForumTopicInfo info;
      td::parse(info, parser);
      parser.fetch_end();
      long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
      auto restore = td::serialize(info);
      std::printf("p ok=%d errpos=%lld left=%zu restore=%s\n", static_cast<int>(parser.get_error() == nullptr),
                  error_pos, parser.get_left_len(), hex_bytes(restore).c_str());
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}