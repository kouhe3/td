// Oracle for `td::UnreadMessageReaction` (`td/telegram/MessageReaction.hpp:80-98`)
// limited to its `store`/`parse` templates. No `Td`, no actor.
//
// Wire layout:
//   uint32 flags with a single declared bit `is_big_`, then `reaction_type_`
//   (`ReactionType`), which is one TL string — `""` / an emoji / `#` +
//   base64 / `$` — and `sender_dialog_id_` (a bare `int64`). `ReactionType::store`
//   starts with `CHECK(!is_empty())`, so the empty reaction cannot be stored at
//   all; `UnreadMessageReaction::parse` checks it *after* both fields and fails
//   with "Invalid unread message reaction" at the current position, so the
//   rejected object can never be written back (`restore=-`).
//
// Commands:
//   st <is-big> <reaction-hex> <dialog-id>
//   p <wire-hex>
//   --check store_empty        store a default-constructed reaction (aborts)
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> restore=<hex|->   (`-` when unstoreable)
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tddb -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/unread_message_reaction_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/unread_message_reaction_probe.exe

#include "td/telegram/MessageReaction.h"
#include "td/telegram/MessageReaction.hpp"
#include "td/telegram/ReactionType.h"
#include "td/telegram/ReactionType.hpp"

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

td::UnreadMessageReaction build(const vector<Slice> &tokens) {
  if (tokens.size() != 4) {
    std::fprintf(stderr, "st wants 3 arguments, got %zu\n", tokens.size() - 1);
    std::exit(2);
  }
  return td::UnreadMessageReaction(td::ReactionType(decode_hex(tokens[2])), td::DialogId(parse_i64(tokens[3])),
                                   tokens[1] == Slice("1"));
}

int check_case(Slice name) {
  if (name == "store_empty") {
    td::UnreadMessageReaction unread_reaction(td::ReactionType(), td::DialogId(static_cast<td::int64>(42)), false);
    std::printf("before\n");
    std::fflush(stdout);
    auto bytes = td::serialize(unread_reaction);
    std::printf("after len=%zu\n", bytes.size());
    return 0;
  }
  std::fprintf(stderr, "unknown check case\n");
  return 2;
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc == 3 && std::strcmp(argv[1], "--check") == 0) {
    return check_case(Slice(argv[2]));
  }
  if (argc != 2) {
    std::fprintf(stderr, "usage: unread_message_reaction_probe <script.txt> | --check <case>\n");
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
      auto unread_reaction = build(tokens);
      auto bytes = td::serialize(unread_reaction);
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      auto raw = decode_hex(tokens[1]);
      td::TlParser parser{Slice(raw)};
      td::UnreadMessageReaction unread_reaction;
      td::parse(unread_reaction, parser);
      parser.fetch_end();
      long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
      std::printf("p ok=%d errpos=%lld left=%zu restore=", static_cast<int>(parser.get_error() == nullptr),
                  error_pos, parser.get_left_len());
      if (unread_reaction.reaction_type_.is_empty()) {
        std::printf("-\n");
      } else {
        auto restore = td::serialize(unread_reaction);
        std::printf("%s\n", hex_bytes(restore).c_str());
      }
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}