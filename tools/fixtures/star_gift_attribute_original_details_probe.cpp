// Oracle for `td::StarGiftAttributeOriginalDetails`
// (`td/telegram/StarGiftAttribute.h:102-130`) and its `store`/`parse`
// templates (`td/telegram/StarGiftAttribute.hpp:79-138`).
//
// `store` starts with `CHECK(is_valid())`: `(sender == DialogId() ||
// sender.is_valid()) && receiver.is_valid() && date > 0`. Then a `uint32` flag
// word with four bits —
//   bit0 `sender.get_type() == User`,
//   bit1 `!message_.is_empty()` (only the text counts; entities alone do not),
//   bit2 `sender != DialogId() && !bit0`,
//   bit3 `receiver.get_type() != User` —
// the sender (a `UserId` int64 when bit0, a `DialogId` int64 when bit2,
// otherwise nothing), the receiver (a `DialogId` int64 when bit3, otherwise a
// `UserId` int64), `date_` (int32) and the optional `FormattedText` (a TL string
// plus an entity vector).
//
// `parse` never validates: a hand-written wire can build an invalid object,
// whose store would abort, so `p` prints `valid=` and only restores valid
// objects. `UserId::parse` switches at `Version::Support64BitIds` (33): the
// probe needs a parser with `version()`.
//
// Commands (blank lines and '#' comments skipped):
//   st <sender int64> <receiver int64> <date int32> <text-hex|->_hex>
//      <type:offset:length csv|->
//   p <wire-hex>                  parse at version Next - 1 (64-bit user ids)
//   pv <version> <wire-hex>       parse at an explicit version
//   --check store <spec>          build and store a 5-argument spec; aborts when invalid
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> valid=<0|1> sender=<int64> stype=<0..4>
//     receiver=<int64> rtype=<0..4> date=<int32> text=<hex|-> entities=<csv|->
//     restore=<hex|->
//   pv version=<n> ok=... (same tail)
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/star_gift_attribute_original_details_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/star_gift_attribute_original_details_probe.exe

#include "td/telegram/MessageEntity.h"
#include "td/telegram/MessageEntity.hpp"
#include "td/telegram/StarGiftAttribute.h"
#include "td/telegram/StarGiftAttribute.hpp"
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

#ifdef _WIN32
#include <windows.h>
#endif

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

vector<Slice> split_char(Slice text, char separator) {
  vector<Slice> parts;
  while (!text.empty()) {
    size_t i = 0;
    while (i < text.size() && text[i] != separator) {
      i++;
    }
    parts.push_back(text.substr(0, i));
    text.remove_prefix(i);
    if (!text.empty()) {
      text.remove_prefix(1);
    }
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

td::MessageEntity parse_entity(Slice item) {
  auto parts = split_char(item, ':');
  if (parts.size() != 3) {
    std::fprintf(stderr, "entity wants type:offset:length\n");
    std::exit(2);
  }
  return td::MessageEntity(static_cast<td::MessageEntity::Type>(parse_i32(parts[0])), parse_i32(parts[1]),
                          parse_i32(parts[2]));
}

string entities_text(const vector<td::MessageEntity> &entities) {
  if (entities.empty()) {
    return string("-");
  }
  string result;
  for (size_t i = 0; i < entities.size(); i++) {
    if (i != 0) {
      result.push_back(',');
    }
    result += std::to_string(static_cast<long long>(static_cast<td::int32>(entities[i].type)));
    result.push_back(':');
    result += std::to_string(static_cast<long long>(entities[i].offset));
    result.push_back(':');
    result += std::to_string(static_cast<long long>(entities[i].length));
  }
  return result;
}

string hex_or_dash(const string &bytes) {
  return bytes.empty() ? string("-") : hex_bytes(bytes);
}

// args: sender receiver date text-hex entities-csv
td::StarGiftAttributeOriginalDetails build_details(const vector<Slice> &args) {
  if (args.size() != 5) {
    std::fprintf(stderr, "st wants 5 arguments\n");
    std::exit(2);
  }
  td::StarGiftAttributeOriginalDetails value;
  value.sender_dialog_id_ = td::DialogId(parse_i64(args[0]));
  value.receiver_dialog_id_ = td::DialogId(parse_i64(args[1]));
  value.date_ = parse_i32(args[2]);
  value.message_.text = decode_hex(args[3]);
  for (auto item : split_char(args[4], ',')) {
    if (item == "-") {
      continue;
    }
    value.message_.entities.push_back(parse_entity(item));
  }
  return value;
}

void print_details(Slice prefix, const td::StarGiftAttributeOriginalDetails &value, VersionedParser &parser) {
  parser.fetch_end();
  long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
  bool valid = value.is_valid();
  string restore = valid ? hex_bytes(td::serialize(value)) : string("-");
  std::printf(
      "%.*s ok=%d errpos=%lld left=%zu valid=%d sender=%lld stype=%d receiver=%lld rtype=%d date=%d text=%s "
      "entities=%s restore=%s\n",
      static_cast<int>(prefix.size()), prefix.data(), static_cast<int>(parser.get_error() == nullptr), error_pos,
      parser.get_left_len(), static_cast<int>(valid), static_cast<long long>(value.sender_dialog_id_.get()),
      static_cast<int>(value.sender_dialog_id_.get_type()), static_cast<long long>(value.receiver_dialog_id_.get()),
      static_cast<int>(value.receiver_dialog_id_.get_type()), value.date_, hex_or_dash(value.message_.text).c_str(),
      entities_text(value.message_.entities).c_str(), restore.c_str());
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
#ifdef _WIN32
  SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX | SEM_NOALIGNMENTFAULTEXCEPT | SEM_NOOPENFILEERRORBOX);
#endif
  if (argc == 4 && std::strcmp(argv[1], "--check") == 0) {
    if (std::strcmp(argv[2], "store") != 0) {
      std::fprintf(stderr, "unknown check\n");
      return 2;
    }
    auto args = split_tokens(trim_line(Slice(argv[3])));
    auto bytes = td::serialize(build_details(args));
    std::printf("survived len=%zu\n", bytes.size());
    return 0;
  }
  if (argc != 2) {
    std::fprintf(stderr, "usage: star_gift_attribute_original_details_probe <script.txt> | --check store <spec>\n");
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
      auto bytes = td::serialize(build_details(args));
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
      td::StarGiftAttributeOriginalDetails value;
      td::parse(value, parser);
      string prefix = explicit_version ? "pv version=" + std::to_string(static_cast<long long>(version)) : string("p");
      print_details(Slice(prefix), value, parser);
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}