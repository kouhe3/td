// Oracle for `td::DialogInviteLink` (`td/telegram/DialogInviteLink.h:19-49`)
// and its `store`/`parse` templates (`td/telegram/DialogInviteLink.hpp:19-118`).
//
// The wire is an eleven-bit `uint32` flag word —
//   bit0 `is_revoked`, bit1 `is_permanent`,
//   bit2/3/4/5/6 `expire_date`/`usage_limit`/`usage_count`/`edit_date`/
//     `request_count` non-zero,
//   bit7 `creates_join_request`,
//   bit8 `title` non-empty, bit9 `!pricing.is_empty()`,
//   bit10 `expired_usage_count` non-zero —
// then the always-written invite link (TL string), `creator_user_id` (int64),
// `date` (int32), the optional int32 fields in flag order, the optional title,
// the optional `StarSubscriptionPricing` (a zero flag word, an int32 period and
// an int64 amount) and the optional expired usage count.
//
// `store` has no CHECK and validates nothing. `parse` records unknown flags
// above bit10 as an error at offset 4 and keeps going; its last statement is
// `if (creates_join_request_) usage_limit_ = 0;`, so a wire with bit7 loses
// bit3 on restore. `UserId::store` is always an int64 while `UserId::parse`
// switches at `Version::Support64BitIds` (33): the probe needs a parser with
// `version()`.
//
// Commands (blank lines and '#' comments skipped):
//   st <creator int64> <date int32> <invite-hex|-> <title-hex|-> <revoked>
//      <permanent> <expire int32> <usage_limit> <usage_count> <edit_date>
//      <request_count> <join_request> <period int32> <amount int64>
//      <expired_usage_count int32>
//   p <wire-hex>                  parse at version Next - 1 (64-bit user ids)
//   pv <version> <wire-hex>       parse at an explicit version
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> valid=<0|1> invite=<hex|-> creator=<int64>
//     date=<int32> title=<hex|-> revoked=<0|1> permanent=<0|1> expire=<int32>
//     usage_limit=<int32> usage_count=<int32> edit=<int32> request=<int32>
//     join=<0|1> period=<int32> amount=<int64> expired=<int32> restore=<hex>
//   pv version=<n> ok=... (same tail)
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/dialog_invite_link_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/dialog_invite_link_probe.exe

#include "td/telegram/DialogInviteLink.h"
#include "td/telegram/DialogInviteLink.hpp"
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

namespace {

using td::Slice;
using td::string;
using td::vector;

// `TlParser` without the `Global` context: `UserId::parse` needs `version()`.
struct VersionedParser : td::TlParser {
  VersionedParser(Slice slice, td::int32 version) : td::TlParser(slice), version_(version) {
  }

  td::int32 version() const {
    return version_;
  }

 private:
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

td::int32 parse_i32(Slice token) {
  return static_cast<td::int32>(parse_i64(token));
}

bool parse_bool(Slice token) {
  return parse_i64(token) != 0;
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

string hex_or_dash(const string &bytes) {
  return bytes.empty() ? string("-") : hex_bytes(bytes);
}

// args: creator date invite-hex title-hex revoked permanent expire usage_limit
//       usage_count edit_date request_count join_request period amount
//       expired_usage_count
td::DialogInviteLink build_invite_link(const vector<Slice> &args) {
  if (args.size() != 15) {
    std::fprintf(stderr, "st wants 15 arguments\n");
    std::exit(2);
  }
  td::DialogInviteLink value;
  value.creator_user_id_ = td::UserId(parse_i64(args[0]));
  value.date_ = parse_i32(args[1]);
  value.invite_link_ = decode_hex(args[2]);
  value.title_ = decode_hex(args[3]);
  value.is_revoked_ = parse_bool(args[4]);
  value.is_permanent_ = parse_bool(args[5]);
  value.expire_date_ = parse_i32(args[6]);
  value.usage_limit_ = parse_i32(args[7]);
  value.usage_count_ = parse_i32(args[8]);
  value.edit_date_ = parse_i32(args[9]);
  value.request_count_ = parse_i32(args[10]);
  value.creates_join_request_ = parse_bool(args[11]);
  value.pricing_.period_ = parse_i32(args[12]);
  value.pricing_.amount_ = parse_i64(args[13]);
  value.expired_usage_count_ = parse_i32(args[14]);
  return value;
}

void print_invite_link(Slice prefix, const td::DialogInviteLink &value, VersionedParser &parser) {
  parser.fetch_end();
  long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
  string restore = hex_bytes(td::serialize(value));
  std::printf(
      "%.*s ok=%d errpos=%lld left=%zu valid=%d invite=%s creator=%lld date=%d title=%s revoked=%d permanent=%d "
      "expire=%d usage_limit=%d usage_count=%d edit=%d request=%d join=%d period=%d amount=%lld expired=%d "
      "restore=%s\n",
      static_cast<int>(prefix.size()), prefix.data(), static_cast<int>(parser.get_error() == nullptr), error_pos,
      parser.get_left_len(), static_cast<int>(value.is_valid()), hex_or_dash(value.invite_link_).c_str(),
      static_cast<long long>(value.creator_user_id_.get()), value.date_, hex_or_dash(value.title_).c_str(),
      static_cast<int>(value.is_revoked_), static_cast<int>(value.is_permanent_), value.expire_date_,
      value.usage_limit_, value.usage_count_, value.edit_date_, value.request_count_,
      static_cast<int>(value.creates_join_request_), value.pricing_.period_,
      static_cast<long long>(value.pricing_.amount_), value.expired_usage_count_, restore.c_str());
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: dialog_invite_link_probe <script.txt>\n");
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
      vector<Slice> args(tokens.begin() + 1, tokens.end());
      auto bytes = td::serialize(build_invite_link(args));
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p" || command == "pv") {
      bool explicit_version = command == "pv";
      if (tokens.size() != (explicit_version ? 3u : 2u)) {
        std::fprintf(stderr, "p wants a wire; pv wants a version and a wire\n");
        return 2;
      }
      auto version = explicit_version ? parse_i32(tokens[1]) : static_cast<td::int32>(td::Version::Next) - 1;
      auto raw = decode_hex(tokens[explicit_version ? 2 : 1]);
      VersionedParser parser{Slice(raw), version};
      td::DialogInviteLink value;
      td::parse(value, parser);
      string prefix = explicit_version ? "pv version=" + std::to_string(static_cast<long long>(version)) : string("p");
      print_invite_link(Slice(prefix), value, parser);
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}