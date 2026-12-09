// Oracle for `td::ReferralProgramInfo`
// (`td/telegram/ReferralProgramInfo.h:17-52`) and its `store`/`parse`
// templates (`td/telegram/ReferralProgramInfo.hpp:19-54`).
//
// Wire: a `uint32` flag word with two **derived** bits —
//   bit0 `has_end_date = end_date_ != 0` (negative dates included),
//   bit1 `has_daily_star_amount = daily_star_amount_ != StarAmount()`
//        (either the int64 star count or the int32 nanostar count nonzero);
// then the always-written nested `ReferralProgramParameters` (its own derived
// `month_count_ != 0` bit, the `commission_` int32, the optional month count
// int32), then `end_date_` (int32) when bit0 is set, then the nested
// `StarAmount` (int64 + int32) when bit1 is set.
//
// The default object is 12 bytes (outer flags + parameters flags + commission),
// but the nested parameters are invalid for `commission_ == 0`, so parsing the
// all-zero wire records errpos 12. `store` does not validate: out-of-range
// commissions and months, negative dates and negative star amounts are
// written as-is. `parse` validates after every field is read:
// `is_valid() = parameters_.is_valid() && end_date_ >= 0`, so a negative end
// date is stored and round-tripped but leaves the parser failed at the last
// read position; the nested parameters' own check runs first and the earliest
// error wins. `store` recomputes both derived bits, so a set bit with a zero
// value re-stores without its segment. No CHECK and no version branch, so no
// abort pair and a bare `td::TlParser` is enough. Fields are private:
// `-fno-access-control` required. No `Td`, no actor.
//
// Commands (blank lines and '#' comments skipped):
//   st <commission int32> <months int32> <end-date int32> <stars int64> <nano int32>
//   p <wire-hex>
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> commission=<n> months=<n> pvalid=<0|1> end_date=<n> stars=<n> nano=<n> valid=<0|1> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/referral_program_info_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/referral_program_info_probe.exe

#include "td/telegram/ReferralProgramInfo.h"
#include "td/telegram/ReferralProgramInfo.hpp"
#include "td/telegram/ReferralProgramParameters.h"
#include "td/telegram/ReferralProgramParameters.hpp"
#include "td/telegram/StarAmount.h"
#include "td/telegram/StarAmount.hpp"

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

td::ReferralProgramInfo build_info(const vector<Slice> &tokens) {
  if (tokens.size() != 6) {
    std::fprintf(stderr, "st wants 5 arguments, got %zu\n", tokens.size() - 1);
    std::exit(2);
  }
  td::ReferralProgramInfo info;
  info.parameters_.commission_ = parse_i32(tokens[1]);
  info.parameters_.month_count_ = parse_i32(tokens[2]);
  info.end_date_ = parse_i32(tokens[3]);
  info.daily_star_amount_.star_count_ = parse_i64(tokens[4]);
  info.daily_star_amount_.nanostar_count_ = parse_i32(tokens[5]);
  return info;
}

void parse_and_print(Slice raw) {
  td::TlParser parser{raw};
  td::ReferralProgramInfo info;
  td::parse(info, parser);
  parser.fetch_end();
  long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
  auto restore = td::serialize(info);
  std::printf(
      "p ok=%d errpos=%lld left=%zu commission=%d months=%d pvalid=%d end_date=%d stars=%lld nano=%d valid=%d "
      "restore=%s\n",
      static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
      info.parameters_.commission_, info.parameters_.month_count_,
      static_cast<int>(info.parameters_.is_valid()), info.end_date_,
      static_cast<long long>(info.daily_star_amount_.star_count_), info.daily_star_amount_.nanostar_count_,
      static_cast<int>(info.is_valid()), hex_bytes(restore).c_str());
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: referral_program_info_probe <script.txt>\n");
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
      auto bytes = td::serialize(build_info(tokens));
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