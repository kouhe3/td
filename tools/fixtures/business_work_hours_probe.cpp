// Oracle for `td::BusinessWorkHours` (`td/telegram/BusinessWorkHours.hpp:14-45`)
// plus its nested private `td::BusinessWorkHours::WorkHoursInterval`
// (`BusinessWorkHours.h:44-62`), limited to their `store`/`parse` templates.
// No `Td`: the object face (`is_empty`, `sanitize_work_hours`,
// `combine_work_hour_intervals`, `get_business_opening_hours_object`,
// `get_next_open_close_in`) is not driven here.
//
// Wire layout:
//   `BusinessWorkHours`: a `uint32` flag word with **zero** declared bits (the
//   macro pair still writes it, so `store` always emits 0 and `parse` rejects
//   any set bit), then `vector<WorkHoursInterval>` (`int32` count, each
//   interval two `int32`) and the `time_zone_id` TL string. `sanitize_work_hours`
//   and `combine_work_hour_intervals` only run in the constructors, so the wire
//   path preserves negative, out-of-order and overlapping intervals.
//   No CHECK: `END_{STORE,PARSE}_FLAGS` see `bit_offset = 0`.
//
// Commands:
//   sti <start> <end>                 one interval through its own pair
//   st <time-zone> <n> <s1> <e1> ...  a whole object ("-" = empty time zone)
//   p <wire-hex>                      parse then restore
//
// Output (one line per command):
//   sti len=<n> bytes=<hex>
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/business_work_hours_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/business_work_hours_probe.exe

#include "td/telegram/BusinessWorkHours.h"
#include "td/telegram/BusinessWorkHours.hpp"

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

td::BusinessWorkHours::WorkHoursInterval build_interval(const vector<Slice> &tokens) {
  if (tokens.size() != 3) {
    std::fprintf(stderr, "sti wants 2 arguments, got %zu\n", tokens.size() - 1);
    std::exit(2);
  }
  td::BusinessWorkHours::WorkHoursInterval interval;
  interval.start_minute_ = parse_int(tokens[1]);
  interval.end_minute_ = parse_int(tokens[2]);
  return interval;
}

td::BusinessWorkHours build(const vector<Slice> &tokens) {
  if (tokens.size() < 3) {
    std::fprintf(stderr, "st wants a time zone and an interval count\n");
    std::exit(2);
  }
  td::BusinessWorkHours work_hours;
  if (tokens[1] != "-") {
    work_hours.time_zone_id_ = tokens[1].str();
  }
  auto count = parse_i64(tokens[2]);
  if (count < 0 || static_cast<size_t>(count) * 2 != tokens.size() - 3) {
    std::fprintf(stderr, "st wants 2 numbers per interval\n");
    std::exit(2);
  }
  work_hours.work_hours_.reserve(static_cast<size_t>(count));
  for (td::int64 i = 0; i < count; i++) {
    auto start = parse_int(tokens[3 + 2 * i]);
    auto end = parse_int(tokens[3 + 2 * i + 1]);
    work_hours.work_hours_.emplace_back(start, end);
  }
  return work_hours;
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: business_work_hours_probe <script.txt>\n");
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
    if (command == "sti") {
      auto interval = build_interval(tokens);
      auto bytes = td::serialize(interval);
      std::printf("sti len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "st") {
      auto work_hours = build(tokens);
      auto bytes = td::serialize(work_hours);
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      auto raw = decode_hex(tokens[1]);
      td::TlParser parser{raw};
      td::BusinessWorkHours work_hours;
      td::parse(work_hours, parser);
      parser.fetch_end();
      long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
      auto restore = td::serialize(work_hours);
      std::printf("p ok=%d errpos=%lld left=%zu restore=%s\n", static_cast<int>(parser.get_error() == nullptr),
                  error_pos, parser.get_left_len(), hex_bytes(restore).c_str());
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}