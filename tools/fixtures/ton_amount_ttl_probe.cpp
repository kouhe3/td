// Oracle for `td/telegram/TonAmount.{h,cpp}` and `td/telegram/MessageTtl.{h,cpp}`,
// driven by a script:
//
//   ton_amount_ttl_probe <script.txt>
//
// Commands: `toncount <amount> <allow>` (static `get_ton_count`),
// `tonobj <amount> <allow>` (the `telegram_api::starsTonAmount` constructor),
// `tonnull`, `toneq <a1> <a2> <allow>`, `ttl <period>`, `ttleq <p1> <p2>`.
//
// Build:
//
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/ton_amount_ttl_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/tdutils/libtdutils.a
//   C:/projects/td/.td-build/tdactor/libtdactor.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/ton_amount_ttl_probe.exe
//
// Facts this probe encodes (docs/facts.md F391): `TonAmount::get_ton_count` clamps
// at `1 << 51` on both sides and returns 0 for a negative amount that is not
// allowed; `MessageTtl` zeroes a negative period inside the constructor, so both
// accessors read 0. Neither face has a CHECK/UNREACHABLE path.

#include "td/telegram/MessageTtl.h"
#include "td/telegram/TonAmount.h"
#include "td/telegram/telegram_api.h"

#include "td/utils/Slice.h"
#include "td/utils/StringBuilder.h"
#include "td/utils/misc.h"

#include <cstdio>
#include <cstring>
#include <fstream>
#include <string>
#include <vector>

using td::Slice;

namespace {

std::string read_all(const char *path) {
  std::ifstream in(path, std::ios::binary);
  if (!in) {
    std::fprintf(stderr, "cannot open %s\n", path);
    std::exit(2);
  }
  return std::string((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
}

std::vector<Slice> split_tokens(Slice line) {
  std::vector<Slice> tokens;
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
  return td::to_integer<td::int64>(token);
}

td::int32 parse_i32(Slice token) {
  return td::to_integer<td::int32>(token);
}

bool parse_allow(Slice token) {
  return parse_i32(token) != 0;
}

std::string render(const td::TonAmount &amount) {
  td::StringBuilder sb;
  sb << amount;
  return sb.as_cslice().str();
}

std::string render(const td::MessageTtl &ttl) {
  td::StringBuilder sb;
  sb << ttl;
  return sb.as_cslice().str();
}

td::TonAmount make_ton(td::int64 value, bool allow_negative) {
  return td::TonAmount(td::telegram_api::make_object<td::telegram_api::starsTonAmount>(value), allow_negative);
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: ton_amount_ttl_probe <script.txt>\n");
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
    if (command == "toncount") {
      auto amount = parse_i64(tokens[1]);
      auto allow = parse_allow(tokens[2]);
      std::printf("toncount=%lld allow=%d count=%lld\n", static_cast<long long>(amount), static_cast<int>(allow),
                  static_cast<long long>(td::TonAmount::get_ton_count(amount, allow)));
    } else if (command == "tonobj") {
      auto amount = parse_i64(tokens[1]);
      auto allow = parse_allow(tokens[2]);
      auto object = make_ton(amount, allow);
      std::printf("tonobj=%lld allow=%d value=%lld positive=%d print=%s\n", static_cast<long long>(amount),
                  static_cast<int>(allow), static_cast<long long>(object.get_ton_amount()),
                  static_cast<int>(object.is_positive()), render(object).c_str());
    } else if (command == "tonnull") {
      td::TonAmount object;
      std::printf("tonnull value=%lld positive=%d print=%s\n", static_cast<long long>(object.get_ton_amount()),
                  static_cast<int>(object.is_positive()), render(object).c_str());
    } else if (command == "toneq") {
      auto left = make_ton(parse_i64(tokens[1]), true);
      auto right = make_ton(parse_i64(tokens[2]), true);
      std::printf("toneq=%lld,%lld eq=%d ne=%d\n", static_cast<long long>(parse_i64(tokens[1])),
                  static_cast<long long>(parse_i64(tokens[2])), static_cast<int>(left == right),
                  static_cast<int>(left != right));
    } else if (command == "ttl") {
      auto period = parse_i32(tokens[1]);
      td::MessageTtl ttl(period, "probe");
      std::printf("ttl=%d empty=%d obj=%d input=%d print=%s\n", period, static_cast<int>(ttl.is_empty()),
                  ttl.get_message_auto_delete_time_object(), ttl.get_input_ttl_period(), render(ttl).c_str());
    } else if (command == "ttleq") {
      auto left = td::MessageTtl(parse_i32(tokens[1]), "probe");
      auto right = td::MessageTtl(parse_i32(tokens[2]), "probe");
      std::printf("ttleq=%d,%d eq=%d\n", parse_i32(tokens[1]), parse_i32(tokens[2]), static_cast<int>(left == right));
    } else {
      std::fprintf(stderr, "unknown command %s\n", command.str().c_str());
      return 2;
    }
  }
  return 0;
}