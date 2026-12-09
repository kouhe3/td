// Oracle for `td::SuggestedPost` (`td/telegram/SuggestedPost.h:18-38`)
// and its `store`/`parse` templates (`td/telegram/SuggestedPost.hpp:18-52`).
//
// Wire: a `uint32` flag word with four bits, in this order —
//   bit0 `is_accepted_` and bit1 `is_rejected_` (the two real flags, no
//        payload),
//   bit2 `has_price = !price_.is_empty()`, and `is_empty()` is
//        `price_.type_ == Type::None` (a nonzero amount does NOT make it
//        non-empty),
//   bit3 `has_schedule_date = schedule_date_ != 0` (negative dates included);
// then the nested `SuggestedPostPrice` when bit2 is set (its own derived
// `amount != 0` bit, the always-written `type_` int32, the optional int64
// amount), then `schedule_date_` (int32) when bit3 is set.
//
// The default object is four bytes. Nothing validates: `store` recomputes both
// derived bits, so a wire with bit2 set and `type_ == None` re-stores without
// the price segment, and bit3 with a zero date disappears the same way. No
// CHECK and no version branch, so there is no abort pair and a bare
// `td::TlParser` is enough. Fields are private: `-fno-access-control`
// required. No `Td`, no actor.
//
// Commands (blank lines and '#' comments skipped):
//   st <accepted 0|1> <rejected 0|1> <price-type int32> <amount int64> <schedule-date int32>
//   p <wire-hex>
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> accepted=<0|1> rejected=<0|1> ptype=<int32> amount=<int64> date=<int32> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/suggested_post_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/suggested_post_probe.exe

#include "td/telegram/SuggestedPost.h"
#include "td/telegram/SuggestedPost.hpp"
#include "td/telegram/SuggestedPostPrice.h"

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

td::SuggestedPost build_post(const vector<Slice> &tokens) {
  if (tokens.size() != 6) {
    std::fprintf(stderr, "st wants 5 arguments, got %zu\n", tokens.size() - 1);
    std::exit(2);
  }
  td::SuggestedPost post;
  post.is_accepted_ = tokens[1] == "1";
  post.is_rejected_ = tokens[2] == "1";
  post.price_.type_ = static_cast<td::SuggestedPostPrice::Type>(parse_i32(tokens[3]));
  post.price_.amount_ = parse_i64(tokens[4]);
  post.schedule_date_ = parse_i32(tokens[5]);
  return post;
}

void parse_and_print(Slice raw) {
  td::TlParser parser{raw};
  td::SuggestedPost post;
  td::parse(post, parser);
  parser.fetch_end();
  long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
  auto restore = td::serialize(post);
  std::printf(
      "p ok=%d errpos=%lld left=%zu accepted=%d rejected=%d ptype=%d amount=%lld date=%d restore=%s\n",
      static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
      static_cast<int>(post.is_accepted_), static_cast<int>(post.is_rejected_),
      static_cast<int>(post.price_.type_), static_cast<long long>(post.price_.amount_), post.schedule_date_,
      hex_bytes(restore).c_str());
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: suggested_post_probe <script.txt>\n");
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
      auto bytes = td::serialize(build_post(tokens));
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