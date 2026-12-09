// Oracle for `td::GroupCallMessageLimit` and `td::GroupCallMessageLimits`
// (`td/telegram/GroupCallMessageLimit.h:16-76`) and their `store`/`parse`
// templates (`td/telegram/GroupCallMessageLimit.hpp:15-57`).
//
// `GroupCallMessageLimit` wire: a `uint32` flag word with **no declared bits**
// (`BEGIN/END_STORE_FLAGS` still writes the zero word), then the int64
// `star_count_` and six int32 fields in order: `pin_duration_`,
// `max_text_length_`, `max_emoji_count_`, `color1_`, `color2_`, `color_bg_`.
// The object is always 36 bytes and nothing validates.
//
// `GroupCallMessageLimits` wire: the same zero flag word, then the
// `vector<GroupCallMessageLimit>` -- an int32 count (written even when empty)
// and 36 bytes per element. The default object is 8 bytes. The count guard is
// `left_len() < size` in bytes (`tl_helpers.h:164-176`), so a count above the
// remaining byte count records the error right after the count, while a
// smaller count continues and fails at the first truncated element.
//
// Neither parse validates, neither has a version branch, and neither has a
// CHECK, so there is no abort pair and a bare `td::TlParser` is enough. Fields
// are private: `-fno-access-control` required. No `Td`, no actor.
//
// Commands (blank lines and '#' comments skipped):
//   st <star int64> <pin int32> <text int32> <emoji int32> <c1 int32> <c2 int32> <cbg int32>
//   sl <limits>
//   p <wire-hex>       one limit
//   pl <wire-hex>      the limits container
//
// `<limits>` is `-` (empty vector) or comma-separated `star/pin/text/emoji/c1/c2/cbg`.
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   sl len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> star=<n> pin=<n> text=<n> emoji=<n> c1=<n> c2=<n> cbg=<n> restore=<hex>
//   pl ok=<0|1> errpos=<n> left=<n> n=<count> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/group_call_message_limits_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/group_call_message_limits_probe.exe

#include "td/telegram/GroupCallMessageLimit.h"
#include "td/telegram/GroupCallMessageLimit.hpp"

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

using Limit = td::GroupCallMessageLimit;
using Limits = td::GroupCallMessageLimits;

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

vector<Slice> split_char(Slice line, char sep) {
  vector<Slice> parts;
  while (true) {
    size_t pos = 0;
    while (pos < line.size() && line[pos] != sep) {
      pos++;
    }
    parts.push_back(line.substr(0, pos));
    if (pos == line.size()) {
      break;
    }
    line.remove_prefix(pos + 1);
  }
  return parts;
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

Limit build_limit(Slice spec) {
  auto parts = split_char(spec, '/');
  if (parts.size() != 7) {
    std::fprintf(stderr, "a limit wants 7 slash-separated fields, got %zu\n", parts.size());
    std::exit(2);
  }
  Limit limit;
  limit.star_count_ = parse_i64(parts[0]);
  limit.pin_duration_ = parse_i32(parts[1]);
  limit.max_text_length_ = parse_i32(parts[2]);
  limit.max_emoji_count_ = parse_i32(parts[3]);
  limit.color1_ = parse_i32(parts[4]);
  limit.color2_ = parse_i32(parts[5]);
  limit.color_bg_ = parse_i32(parts[6]);
  return limit;
}

Limit build_limit_args(const vector<Slice> &tokens) {
  if (tokens.size() != 8) {
    std::fprintf(stderr, "st wants 7 arguments, got %zu\n", tokens.size() - 1);
    std::exit(2);
  }
  Limit limit;
  limit.star_count_ = parse_i64(tokens[1]);
  limit.pin_duration_ = parse_i32(tokens[2]);
  limit.max_text_length_ = parse_i32(tokens[3]);
  limit.max_emoji_count_ = parse_i32(tokens[4]);
  limit.color1_ = parse_i32(tokens[5]);
  limit.color2_ = parse_i32(tokens[6]);
  limit.color_bg_ = parse_i32(tokens[7]);
  return limit;
}

Limits build_limits(const vector<Slice> &tokens) {
  if (tokens.size() != 2) {
    std::fprintf(stderr, "sl wants 1 argument, got %zu\n", tokens.size() - 1);
    std::exit(2);
  }
  Limits limits;
  if (tokens[1] == "-") {
    return limits;
  }
  for (auto part : split_char(tokens[1], ',')) {
    limits.limits_.push_back(build_limit(part));
  }
  return limits;
}

void parse_and_print(Slice raw) {
  td::TlParser parser{raw};
  Limit limit;
  td::parse(limit, parser);
  parser.fetch_end();
  long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
  auto restore = td::serialize(limit);
  std::printf("p ok=%d errpos=%lld left=%zu star=%lld pin=%d text=%d emoji=%d c1=%d c2=%d cbg=%d restore=%s\n",
              static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
              static_cast<long long>(limit.star_count_), limit.pin_duration_, limit.max_text_length_,
              limit.max_emoji_count_, limit.color1_, limit.color2_, limit.color_bg_, hex_bytes(restore).c_str());
}

void parse_limits_and_print(Slice raw) {
  td::TlParser parser{raw};
  Limits limits;
  td::parse(limits, parser);
  parser.fetch_end();
  long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
  auto restore = td::serialize(limits);
  std::printf("pl ok=%d errpos=%lld left=%zu n=%zu restore=%s\n", static_cast<int>(parser.get_error() == nullptr),
              error_pos, parser.get_left_len(), limits.limits_.size(), hex_bytes(restore).c_str());
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: group_call_message_limits_probe <script.txt>\n");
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
      auto bytes = td::serialize(build_limit_args(tokens));
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "sl") {
      auto bytes = td::serialize(build_limits(tokens));
      std::printf("sl len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      if (tokens.size() != 2) {
        std::fprintf(stderr, "p wants a wire\n");
        return 2;
      }
      parse_and_print(decode_hex(tokens[1]));
    } else if (command == "pl") {
      if (tokens.size() != 2) {
        std::fprintf(stderr, "pl wants a wire\n");
        return 2;
      }
      parse_limits_and_print(decode_hex(tokens[1]));
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}