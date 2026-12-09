// Oracle for `td::MessageForwardInfo` (`td/telegram/MessageForwardInfo.h:67-100`)
// and its `store`/`parse` templates (`td/telegram/MessageForwardInfo.hpp:68-104`).
//
// Wire: a `uint32` flag word with three bits, in this order —
//   bit0 `is_imported_` (a real stored flag, no payload),
//   bit1 `has_last_message_info = !last_message_info_.is_empty()` (six fields
//        all equal to the default; `is_outgoing_` alone makes it non-empty),
//   bit2 `has_psa_type = !psa_type_.empty()`;
// then `origin_` (its own five derived bits and payload, `MessageOrigin.hpp`),
// then `date_` (int32), then the nested `LastForwardedMessageInfo` when bit1 is
// set, then `psa_type_` (a TL string) when bit2 is set. The default object is
// twelve bytes.
//
// The outer `parse` has no `validate()`, but the nested
// `LastForwardedMessageInfo::parse` still ends with one, so an inconsistent
// nested row is written by `store` yet parses back as `{}` and re-stores with
// the outer bit1 gone. `MessageOrigin::parse` also keeps its
// `CHECK(sender_dialog_id type == Channel)`, reachable through the wrapper, so
// a non-channel or truncated sender dialog aborts the process.
//
// Fields are private: `-fno-access-control` required. No `Td`, no actor.
//
// Commands (blank lines and '#' comments skipped):
//   st <ou> <od> <om> <osig-hex|-> <oname-hex|-> <date> <ldlg> <lmsg> <lsender> <lname-hex|-> <ldate> <lout> <psa-hex|-> <imported>
//   p <wire-hex>
//   pv <version> <wire-hex>   same parse, with `parser.version()` forced
//   --check p <wire-hex>      one parse that must abort; stdout stays empty
//
// `ou`/`od`/`om` are the origin's user/dialog/message ids, `ldlg`/`lmsg`/
// `lsender` the nested row's dialog/message/sender ids; `<*-hex>` is `-` for an
// empty string. `p` parses with `Version::Next - 1` (61), so the nested
// `UserId::parse` takes its `int64` branch; `pv 32` switches it to `int32`
// (`Version::Support64BitIds` is 33).
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> uid=<i64> odlg=<i64> omid=<i64> osig=<hex|-> oname=<hex|-> date=<i32> ldlg=<i64> lmsg=<i64> lsender=<i64> lname=<hex|-> ldate=<i32> lout=<0|1> psa=<hex|-> imported=<0|1> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/message_forward_info_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/message_forward_info_probe.exe

#include "td/telegram/MessageForwardInfo.h"
#include "td/telegram/MessageForwardInfo.hpp"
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
#include <vector>

#ifdef _WIN32
#include <windows.h>
#endif

namespace {

using td::Slice;
using td::string;
using td::vector;

// The nested `MessageOrigin::parse` reads `UserId` through `parser.version()`,
// so the probe pins the parser version explicitly.
struct VersionedParser : td::TlParser {
  td::int32 fixed_version;

  VersionedParser(Slice data, td::int32 version) : td::TlParser(data), fixed_version(version) {
  }

  td::int32 version() const {
    return fixed_version;
  }
};

constexpr td::int32 CURRENT_VERSION = static_cast<td::int32>(td::Version::Next) - 1;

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

td::MessageForwardInfo build_info(const vector<Slice> &tokens) {
  if (tokens.size() != 15) {
    std::fprintf(stderr, "st wants 14 arguments, got %zu\n", tokens.size() - 1);
    std::exit(2);
  }
  td::MessageForwardInfo info;
  info.origin_ = td::MessageOrigin(td::UserId(parse_i64(tokens[1])), td::DialogId(parse_i64(tokens[2])),
                                   td::MessageId(parse_i64(tokens[3])), decode_hex(tokens[4]), decode_hex(tokens[5]));
  info.date_ = parse_i32(tokens[6]);
  info.last_message_info_.dialog_id_ = td::DialogId(parse_i64(tokens[7]));
  info.last_message_info_.message_id_ = td::MessageId(parse_i64(tokens[8]));
  info.last_message_info_.sender_dialog_id_ = td::DialogId(parse_i64(tokens[9]));
  info.last_message_info_.sender_name_ = decode_hex(tokens[10]);
  info.last_message_info_.date_ = parse_i32(tokens[11]);
  info.last_message_info_.is_outgoing_ = tokens[12] == "1";
  info.psa_type_ = decode_hex(tokens[13]);
  info.is_imported_ = tokens[14] == "1";
  return info;
}

void parse_and_print(Slice raw, td::int32 version, bool must_abort) {
  VersionedParser parser{raw, version};
  td::MessageForwardInfo info;
  td::parse(info, parser);
  parser.fetch_end();
  long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
  if (must_abort) {
    std::printf("survived ok=%d errpos=%lld left=%zu\n", static_cast<int>(parser.get_error() == nullptr), error_pos,
                parser.get_left_len());
    return;
  }
  auto restore = td::serialize(info);
  std::printf(
      "p ok=%d errpos=%lld left=%zu uid=%lld odlg=%lld omid=%lld osig=%s oname=%s date=%d ldlg=%lld lmsg=%lld "
      "lsender=%lld lname=%s ldate=%d lout=%d psa=%s imported=%d restore=%s\n",
      static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
      static_cast<long long>(info.origin_.sender_user_id_.get()),
      static_cast<long long>(info.origin_.sender_dialog_id_.get()),
      static_cast<long long>(info.origin_.message_id_.get()), hex_or_dash(info.origin_.author_signature_).c_str(),
      hex_or_dash(info.origin_.sender_name_).c_str(), info.date_,
      static_cast<long long>(info.last_message_info_.dialog_id_.get()),
      static_cast<long long>(info.last_message_info_.message_id_.get()),
      static_cast<long long>(info.last_message_info_.sender_dialog_id_.get()),
      hex_or_dash(info.last_message_info_.sender_name_).c_str(), info.last_message_info_.date_,
      static_cast<int>(info.last_message_info_.is_outgoing_), hex_or_dash(info.psa_type_).c_str(),
      static_cast<int>(info.is_imported_), hex_bytes(restore).c_str());
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
#ifdef _WIN32
  // The `--check` cases abort on purpose; a Windows error dialog would stall
  // the harness until its timeout.
  SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX | SEM_NOALIGNMENTFAULTEXCEPT | SEM_NOOPENFILEERRORBOX);
#endif
  if (argc == 4 && std::strcmp(argv[1], "--check") == 0) {
    if (std::strcmp(argv[2], "p") != 0) {
      std::fprintf(stderr, "unknown check\n");
      return 2;
    }
    parse_and_print(decode_hex(Slice(argv[3])), CURRENT_VERSION, true);
    return 0;
  }
  if (argc != 2) {
    std::fprintf(stderr, "usage: message_forward_info_probe <script.txt> | --check p <wire-hex>\n");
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
    } else if (command == "p" || command == "pv") {
      bool explicit_version = command == "pv";
      if (tokens.size() != (explicit_version ? 3u : 2u)) {
        std::fprintf(stderr, "p wants a wire; pv wants a version and a wire\n");
        return 2;
      }
      auto version = explicit_version ? parse_i32(tokens[1]) : CURRENT_VERSION;
      parse_and_print(decode_hex(tokens[explicit_version ? 2 : 1]), version, false);
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}