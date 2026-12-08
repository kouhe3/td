// Oracle for `td::SuggestedAction` (`td/telegram/SuggestedAction.h:30-104`),
// limited to its `store`/`parse` templates
// (`td/telegram/SuggestedAction.hpp:14-60`).
//
// Wire: a `uint32` flag word with two bits —
//   bit0 `has_dialog_id = dialog_id_ != DialogId()` (raw id != 0),
//   bit1 `has_otherwise_relogin_days = otherwise_relogin_days_ != 0`;
// then `type_` (`Type : int32`, 20 values, Empty = 0, Custom = 15, any int32
// kept verbatim), then the optional `DialogId` (`int64`), then the optional
// `otherwise_relogin_days_` (`int32`), then — **only when `type_ == Custom`** —
// `custom_type_` (TL string), `title_` (FormattedText: TL string +
// `vector<MessageEntity>`), `description_` (same) and `url_` (TL string).
//
// The entity vector uses `MessageEntity::store` (type/offset/length plus
// per-type conditional fields). The probe's `ste` command only builds the six
// plain formatting kinds (Bold/Italic/Code/Underline/Strikethrough/Spoiler).
// Nothing CHECKs; no `Td`, no actor. Fields are public on this struct, so
// `-fno-access-control` is only needed by the included headers.
//
// Commands (blank lines and '#' comments skipped):
//   st <type-int> <dialog-id> <relogin-days> <custom-hex|-> <title-hex|-> <desc-hex|-> <url-hex|->
//   ste <type-int> <dialog-id> <relogin-days> <custom-hex|-> <title-hex|-> <desc-hex|-> <url-hex|-> <etype> <eoff> <elen>
//   p <wire-hex>
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> type=<n> dialog=<n> relogin=<n> custom=<hex|-> title=<hex|-> tent=<list|-> desc=<hex|-> dent=<list|-> url=<hex|-> restore=<hex>
//   (entity lists are `type:offset:length` joined by ",")
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/suggested_action_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/suggested_action_probe.exe

#include "td/telegram/MessageEntity.h"
#include "td/telegram/MessageEntity.hpp"
#include "td/telegram/SuggestedAction.h"
#include "td/telegram/SuggestedAction.hpp"

#include "td/utils/Slice.h"
#include "td/utils/common.h"
#include "td/utils/misc.h"
#include "td/utils/tl_helpers.h"
#include "td/utils/tl_parsers.h"

#include "td/telegram/Version.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <string>
#include <vector>

namespace {

struct VersionedParser : td::TlParser {
  using td::TlParser::TlParser;
  td::int32 version() const {
    return static_cast<td::int32>(td::Version::Next) - 1;
  }
};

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

string hex_or_dash(const string &bytes) {
  return bytes.empty() ? string("-") : hex_bytes(bytes);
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

string entities_text(const vector<td::MessageEntity> &entities) {
  if (entities.empty()) {
    return string("-");
  }
  string result;
  for (size_t i = 0; i < entities.size(); i++) {
    if (i > 0) {
      result.push_back(',');
    }
    result += std::to_string(static_cast<int>(entities[i].type));
    result.push_back(':');
    result += std::to_string(entities[i].offset);
    result.push_back(':');
    result += std::to_string(entities[i].length);
  }
  return result;
}

// st/ste: <type> <dialog> <relogin> <custom> <title> <desc> <url> [etype eoff elen]
td::SuggestedAction build_action(const vector<Slice> &tokens) {
  size_t first = 1;
  if (tokens.size() != first + 7 && tokens.size() != first + 10) {
    std::fprintf(stderr, "action spec wants 7 or 10 arguments\n");
    std::exit(2);
  }
  td::SuggestedAction action;
  action.type_ = static_cast<td::SuggestedAction::Type>(parse_i32(tokens[first]));
  action.dialog_id_ = td::DialogId(parse_i64(tokens[first + 1]));
  action.otherwise_relogin_days_ = parse_i32(tokens[first + 2]);
  action.custom_type_ = decode_hex(tokens[first + 3]);
  action.title_.text = decode_hex(tokens[first + 4]);
  action.description_.text = decode_hex(tokens[first + 5]);
  action.url_ = decode_hex(tokens[first + 6]);
  if (tokens.size() == first + 10) {
    action.title_.entities.emplace_back(static_cast<td::MessageEntity::Type>(parse_i32(tokens[first + 7])),
                                        parse_i32(tokens[first + 8]), parse_i32(tokens[first + 9]));
  }
  return action;
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: suggested_action_probe <script.txt>\n");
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
    if (command == "st" || command == "ste") {
      if (command == "st" && tokens.size() != 8) {
        std::fprintf(stderr, "st wants 7 arguments\n");
        return 2;
      }
      if (command == "ste" && tokens.size() != 11) {
        std::fprintf(stderr, "ste wants 10 arguments\n");
        return 2;
      }
      auto bytes = td::serialize(build_action(tokens));
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      if (tokens.size() != 2) {
        std::fprintf(stderr, "p wants a wire\n");
        return 2;
      }
      auto raw = decode_hex(tokens[1]);
      VersionedParser parser{Slice(raw)};
      td::SuggestedAction action;
      td::parse(action, parser);
      parser.fetch_end();
      long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
      auto restore = td::serialize(action);
      std::printf(
          "p ok=%d errpos=%lld left=%zu type=%d dialog=%lld relogin=%d custom=%s title=%s tent=%s desc=%s "
          "dent=%s url=%s restore=%s\n",
          static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
          static_cast<int>(action.type_), static_cast<long long>(action.dialog_id_.get()),
          action.otherwise_relogin_days_, hex_or_dash(action.custom_type_).c_str(),
          hex_or_dash(action.title_.text).c_str(), entities_text(action.title_.entities).c_str(),
          hex_or_dash(action.description_.text).c_str(), entities_text(action.description_.entities).c_str(),
          hex_or_dash(action.url_).c_str(), hex_bytes(restore).c_str());
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}