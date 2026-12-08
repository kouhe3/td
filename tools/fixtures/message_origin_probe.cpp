// Oracle for `td::MessageOrigin` (`td/telegram/MessageOrigin.hpp:16-67`) limited
// to its `store`/`parse` templates, driven by a script. No `Td`, no actor.
//
// Wire layout (`MessageOrigin.hpp:16-67`):
//   `uint32 flags` -- five bits in `STORE_FLAG` order: has_sender_user_id,
//   has_sender_dialog_id, has_message_id, has_author_signature,
//   has_sender_name. Every bit is computed from the data (`is_valid()` /
//   non-empty), then the five fields follow in the same order when their bit is
//   set: two `int64` ids, an `int64` message id, and two strings.
//   `parse` reads the ids without validating them (so a re-store drops the
//   invalid ones and the flag word changes), and then CHECKs the dialog id's
//   type: only a channel passes, although `store` never checks it.
//
// Commands:
//   st <user> <dialog> <message> <author-hex> <name-hex>
//   p <wire-hex>
//   pv <version> <wire-hex>   same parse, with `parser.version()` forced
//   --check <case>     one parse that must abort; stdout stays empty
//
// `<user>`/`<dialog>`/`<message>` are raw int64 literals; `<*-hex>` is `-` for
// an empty string. Check cases: `dialog_chat`, `dialog_user`, `dialog_secret`,
// `dialog_zero_channel` (the raw `ZERO_CHANNEL_ID`, which `get_type()` calls a
// secret chat), `dialog_none` and `dialog_truncated` (a failed `int64` read
// yields a zero dialog id, which fails the same CHECK).
// `p` parses with `Version::Next - 1` (the db's current version), so
// `UserId::parse` takes its `int64` branch; `pv 32` switches it to `int32`
// (`Version::Support64BitIds` is 33).
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/message_origin_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/message_origin_probe.exe

#include "td/telegram/MessageOrigin.h"
#include "td/telegram/MessageOrigin.hpp"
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

// `UserId` carries a `UserId::parse` that takes `parser.version()` into
// account, so the probe pins the parser version explicitly.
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

td::MessageOrigin build(const vector<Slice> &tokens) {
  if (tokens.size() != 6) {
    std::fprintf(stderr, "st wants 5 arguments, got %zu\n", tokens.size() - 1);
    std::exit(2);
  }
  return td::MessageOrigin(td::UserId(parse_i64(tokens[1])), td::DialogId(parse_i64(tokens[2])),
                           td::MessageId(parse_i64(tokens[3])), decode_hex(tokens[4]), decode_hex(tokens[5]));
}

void parse_and_print(Slice raw, td::int32 version) {
  VersionedParser parser{raw, version};
  td::MessageOrigin origin;
  td::parse(origin, parser);
  parser.fetch_end();
  long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
  auto restore = td::serialize(origin);
  std::printf("p ok=%d errpos=%lld left=%zu restore=%s\n", static_cast<int>(parser.get_error() == nullptr),
              error_pos, parser.get_left_len(), hex_bytes(restore).c_str());
}

const char *check_wire(const char *case_name) {
  // `p` wires whose dialog id is not a channel: `parse` CHECKs the type.
  if (std::strcmp(case_name, "dialog_chat") == 0) {
    return "02000000fbffffffffffffff";
  }
  if (std::strcmp(case_name, "dialog_user") == 0) {
    return "020000000500000000000000";
  }
  if (std::strcmp(case_name, "dialog_secret") == 0) {
    // `ZERO_SECRET_CHAT_ID` itself is a channel by the monoforum range.
    return "02000000ffdfb5562efeffff";
  }
  if (std::strcmp(case_name, "dialog_zero_channel") == 0) {
    return "0200000000f05a2b17ffffff";
  }
  if (std::strcmp(case_name, "dialog_none") == 0) {
    return "02000000ffbf6bad5cfcffff";
  }
  if (std::strcmp(case_name, "dialog_truncated") == 0) {
    return "02000000";
  }
  return nullptr;
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
#ifdef _WIN32
  // The `--check` cases abort on purpose; a Windows error dialog would stall
  // the harness.
  SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX | SEM_NOALIGNMENTFAULTEXCEPT | SEM_NOOPENFILEERRORBOX);
#endif
  if (argc == 3 && std::strcmp(argv[1], "--check") == 0) {
    auto wire = check_wire(argv[2]);
    if (wire == nullptr) {
      std::fprintf(stderr, "unknown check case %s\n", argv[2]);
      return 2;
    }
    auto raw = decode_hex(Slice(wire));
    VersionedParser parser{Slice(raw), CURRENT_VERSION};
    td::MessageOrigin origin;
    td::parse(origin, parser);
    parser.fetch_end();
    // Surviving the parse means the CHECK did not fire.
    std::fprintf(stderr, "check %s survived\n", argv[2]);
    return 0;
  }
  if (argc != 2) {
    std::fprintf(stderr, "usage: message_origin_probe <script.txt> | --check <case>\n");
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
      auto origin = build(tokens);
      auto bytes = td::serialize(origin);
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      parse_and_print(decode_hex(tokens[1]), CURRENT_VERSION);
    } else if (command == "pv") {
      parse_and_print(decode_hex(tokens[2]), static_cast<td::int32>(parse_i64(tokens[1])));
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}