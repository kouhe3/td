// Oracle for the three remaining small wires:
//   * `td::BusinessGreetingMessage` (`BusinessGreetingMessage.hpp:16-33`): a
//     zero-bit flag word (still written), a bare int32 `QuickReplyShortcutId`,
//     the judged `BusinessRecipients` pair and the int32 inactivity days;
//     the default object is 16 bytes;
//   * `td::StarGiftBackground` (`StarGiftBackground.hpp:15-31`): a zero-bit
//     flag word and three int32 colours (centre, edge, text); 16 bytes;
//   * `td::Birthdate` (`Birthdate.hpp:15-23`): one int32, no validation;
//     `is_empty()` is `== 0`.
//
// None of the three validates, none has a CHECK, and none has a version branch
// of its own; `UserId` inside the recipients takes the 8-byte branch. No `Td`,
// no actor. Fields are private: `-fno-access-control` required.
//
// Commands (blank lines and '#' comments skipped):
//   g <shortcut_id> <recipients> <inactivity_days>
//   gp <wire-hex>
//   s <center> <edge> <text>
//   sp <wire-hex>
//   b <value>
//   bp <wire-hex>
//
// `<recipients>` is `-` (default) or `<5 bits>/<users>/<excluded>` where the
// lists are `-` or comma-separated int64s.
//
// Output (one line per command):
//   g len=<n> bytes=<hex>
//   gp ok=<0|1> errpos=<n> left=<n> sid=<n> rbits=<5 bits> users=<csv|-> excl=<csv|-> days=<n> restore=<hex>
//   s len=<n> bytes=<hex>
//   sp ok=<0|1> errpos=<n> left=<n> center=<n> edge=<n> text=<n> restore=<hex>
//   b len=<n> bytes=<hex>
//   bp ok=<0|1> errpos=<n> left=<n> value=<n> empty=<0|1> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/misc_value_wires_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/misc_value_wires_probe.exe

#include "td/telegram/Birthdate.hpp"
#include "td/telegram/BusinessGreetingMessage.hpp"
#include "td/telegram/StarGiftBackground.hpp"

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

namespace {

using td::Slice;
using td::string;
using td::vector;

struct VersionedParser : td::TlParser {
  using td::TlParser::TlParser;
  td::int32 version() const {
    return static_cast<td::int32>(td::Version::Next) - 1;
  }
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

vector<Slice> split(Slice line, char sep) {
  vector<Slice> out;
  if (line.empty()) {
    return out;
  }
  while (true) {
    size_t i = 0;
    while (i < line.size() && line[i] != sep) {
      i++;
    }
    out.push_back(line.substr(0, i));
    if (i == line.size()) {
      break;
    }
    line.remove_prefix(i + 1);
  }
  return out;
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

int hex_digit(char c) {
  if (c >= '0' && c <= '9') {
    return c - '0';
  }
  if (c >= 'a' && c <= 'f') {
    return c - 'a' + 10;
  }
  std::fprintf(stderr, "bad hex digit\n");
  std::exit(2);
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
    result.push_back(static_cast<char>((hex_digit(token[i]) << 4) | hex_digit(token[i + 1])));
  }
  return result;
}

string bits_string(td::uint32 value, int count) {
  string out;
  out.reserve(count);
  for (int i = 0; i < count; i++) {
    out.push_back(((value >> i) & 1) != 0 ? '1' : '0');
  }
  return out;
}

vector<td::UserId> parse_user_ids(Slice token) {
  vector<td::UserId> ids;
  if (token == "-") {
    return ids;
  }
  for (auto part : split(token, ',')) {
    ids.push_back(td::UserId(parse_i64(part)));
  }
  return ids;
}

string format_user_ids(const vector<td::UserId> &ids) {
  if (ids.empty()) {
    return string("-");
  }
  string out;
  bool first = true;
  for (auto &id : ids) {
    if (!first) {
      out.push_back(',');
    }
    first = false;
    out += PSTRING() << id.get();
  }
  return out;
}

td::BusinessRecipients build_recipients(Slice spec) {
  td::BusinessRecipients recipients;
  if (spec == "-") {
    return recipients;
  }
  auto parts = split(spec, '/');
  if (parts.size() != 3 || parts[0].size() != 5) {
    std::fprintf(stderr, "recipients want <5 bits>/<users>/<excluded>\n");
    std::exit(2);
  }
  auto bits = parts[0];
  recipients.existing_chats_ = bits[0] == '1';
  recipients.new_chats_ = bits[1] == '1';
  recipients.contacts_ = bits[2] == '1';
  recipients.non_contacts_ = bits[3] == '1';
  recipients.exclude_selected_ = bits[4] == '1';
  recipients.user_ids_ = parse_user_ids(parts[1]);
  recipients.excluded_user_ids_ = parse_user_ids(parts[2]);
  return recipients;
}

string format_recipient_bits(const td::BusinessRecipients &recipients) {
  td::uint32 bits = static_cast<td::uint32>(recipients.existing_chats_) |
                    (static_cast<td::uint32>(recipients.new_chats_) << 1) |
                    (static_cast<td::uint32>(recipients.contacts_) << 2) |
                    (static_cast<td::uint32>(recipients.non_contacts_) << 3) |
                    (static_cast<td::uint32>(recipients.exclude_selected_) << 4);
  return bits_string(bits, 5);
}

void parse_greeting(Slice raw) {
  VersionedParser parser{raw};
  td::BusinessGreetingMessage value;
  td::parse(value, parser);
  parser.fetch_end();
  long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
  auto restore = td::serialize(value);
  std::printf("gp ok=%d errpos=%lld left=%zu sid=%d rbits=%s users=%s excl=%s days=%d restore=%s\n",
              static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
              value.shortcut_id_.get(), format_recipient_bits(value.recipients_).c_str(),
              format_user_ids(value.recipients_.user_ids_).c_str(),
              format_user_ids(value.recipients_.excluded_user_ids_).c_str(), value.inactivity_days_,
              hex_bytes(restore).c_str());
}

void parse_background(Slice raw) {
  VersionedParser parser{raw};
  td::StarGiftBackground value;
  td::parse(value, parser);
  parser.fetch_end();
  long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
  auto restore = td::serialize(value);
  std::printf("sp ok=%d errpos=%lld left=%zu center=%d edge=%d text=%d restore=%s\n",
              static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
              value.center_color_, value.edge_color_, value.text_color_, hex_bytes(restore).c_str());
}

void parse_birthdate(Slice raw) {
  VersionedParser parser{raw};
  td::Birthdate value;
  td::parse(value, parser);
  parser.fetch_end();
  long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
  auto restore = td::serialize(value);
  std::printf("bp ok=%d errpos=%lld left=%zu value=%d empty=%d restore=%s\n",
              static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(), value.birthdate_,
              static_cast<int>(value.is_empty()), hex_bytes(restore).c_str());
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: misc_value_wires_probe <script.txt>\n");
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
    if (command == "g") {
      if (tokens.size() != 4) {
        std::fprintf(stderr, "g wants shortcut, recipients and days\n");
        return 2;
      }
      td::BusinessGreetingMessage value;
      value.shortcut_id_ = td::QuickReplyShortcutId(parse_i32(tokens[1]));
      value.recipients_ = build_recipients(tokens[2]);
      value.inactivity_days_ = parse_i32(tokens[3]);
      auto bytes = td::serialize(value);
      std::printf("g len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "gp") {
      if (tokens.size() != 2) {
        std::fprintf(stderr, "gp wants a wire\n");
        return 2;
      }
      parse_greeting(decode_hex(tokens[1]));
    } else if (command == "s") {
      if (tokens.size() != 4) {
        std::fprintf(stderr, "s wants three colours\n");
        return 2;
      }
      td::StarGiftBackground value;
      value.center_color_ = parse_i32(tokens[1]);
      value.edge_color_ = parse_i32(tokens[2]);
      value.text_color_ = parse_i32(tokens[3]);
      auto bytes = td::serialize(value);
      std::printf("s len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "sp") {
      if (tokens.size() != 2) {
        std::fprintf(stderr, "sp wants a wire\n");
        return 2;
      }
      parse_background(decode_hex(tokens[1]));
    } else if (command == "b") {
      if (tokens.size() != 2) {
        std::fprintf(stderr, "b wants a value\n");
        return 2;
      }
      td::Birthdate value;
      value.birthdate_ = parse_i32(tokens[1]);
      auto bytes = td::serialize(value);
      std::printf("b len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "bp") {
      if (tokens.size() != 2) {
        std::fprintf(stderr, "bp wants a wire\n");
        return 2;
      }
      parse_birthdate(decode_hex(tokens[1]));
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}
