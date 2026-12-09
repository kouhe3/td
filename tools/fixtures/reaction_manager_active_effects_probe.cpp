// Oracle for `td::ReactionManager::ActiveEffects`
// (`td/telegram/ReactionManager.h:236-250`) and its `store`/`parse` templates
// (`td/telegram/ReactionManager.hpp:188-224`).
//
// Wire: a `uint32` flag word with two **derived** bits --
//   bit0 `has_reaction_effects = !reaction_effects_.empty()`,
//   bit1 `has_sticker_effects = !sticker_effects_.empty()`;
// then each nonempty vector as an int32 count followed by the bare int64
// `MessageEffectId`s (`MessageEffectId.h:44-52`), the reaction vector first.
//
// The default object is 4 bytes (flags only). Nothing validates: store never
// checks the ids, and a wire with a set bit and a zero count consumes the
// count and drops the bit on restore. The `vector` count guard is
// `left_len() < size` in **bytes** (`tl_helpers.h:164-176`), so a count above
// the remaining byte count records the error right after the count, while a
// smaller count continues and fails at the first truncated element. No CHECK
// and no version branch, so no abort pair and a bare `td::TlParser` is enough.
// The nested struct is private: `-fno-access-control` required. No `Td`, no
// actor.
//
// Commands (blank lines and '#' comments skipped):
//   st <reaction-ids> <sticker-ids>
//   p <wire-hex>
//
// Each id list is `-` (empty) or comma-separated int64 ids.
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> r=<id,id> s=<id,id> empty=<0|1> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/reaction_manager_active_effects_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/reaction_manager_active_effects_probe.exe

#include "td/telegram/MessageEffectId.h"
#include "td/telegram/ReactionManager.h"
#include "td/telegram/ReactionManager.hpp"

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

using ActiveEffects = td::ReactionManager::ActiveEffects;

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

vector<td::MessageEffectId> parse_ids(Slice token) {
  vector<td::MessageEffectId> ids;
  if (token == "-") {
    return ids;
  }
  while (true) {
    size_t comma = 0;
    while (comma < token.size() && token[comma] != ',') {
      comma++;
    }
    ids.push_back(td::MessageEffectId(parse_i64(token.substr(0, comma))));
    if (comma == token.size()) {
      break;
    }
    token.remove_prefix(comma + 1);
  }
  return ids;
}

string ids_text(const vector<td::MessageEffectId> &ids) {
  if (ids.empty()) {
    return "-";
  }
  string result;
  for (size_t i = 0; i < ids.size(); i++) {
    if (i != 0) {
      result.push_back(',');
    }
    result += std::to_string(ids[i].get());
  }
  return result;
}

ActiveEffects build_effects(const vector<Slice> &tokens) {
  if (tokens.size() != 3) {
    std::fprintf(stderr, "st wants 2 arguments, got %zu\n", tokens.size() - 1);
    std::exit(2);
  }
  ActiveEffects effects;
  effects.reaction_effects_ = parse_ids(tokens[1]);
  effects.sticker_effects_ = parse_ids(tokens[2]);
  return effects;
}

void parse_and_print(Slice raw) {
  td::TlParser parser{raw};
  ActiveEffects effects;
  td::parse(effects, parser);
  parser.fetch_end();
  long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
  auto restore = td::serialize(effects);
  std::printf("p ok=%d errpos=%lld left=%zu r=%s s=%s empty=%d restore=%s\n",
              static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
              ids_text(effects.reaction_effects_).c_str(), ids_text(effects.sticker_effects_).c_str(),
              static_cast<int>(effects.is_empty()), hex_bytes(restore).c_str());
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: reaction_manager_active_effects_probe <script.txt>\n");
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
      auto bytes = td::serialize(build_effects(tokens));
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      if (tokens.size() != 2) {
        std::fprintf(stderr, "p wants a wire\n");
        return 2;
      }
      parse_and_print(decode_hex(tokens[1]));
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}