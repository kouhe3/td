// Oracle for `td::BusinessConnectedBot` (`td/telegram/BusinessConnectedBot.h:21-72`)
// and its `store`/`parse` templates (`td/telegram/BusinessConnectedBot.hpp:19-76`).
// No `Td`, no actor.
//
// Wire (store order):
//   * a uint32 flag word with five bits: bit0 `can_reply` (a local constant
//     false in store), bit1 `has_rights` (a local constant true), bit2
//     `has_device`, bit3 `has_location`, bit4 `has_date` -- the three derived
//     from the members;
//   * `user_id_` (a `UserId`: eight bytes on store, version-branched on parse);
//   * `recipients_` (the seven-bit `BusinessRecipients` word plus its two
//     optional `vector<UserId>` lists);
//   * `rights_` (the fourteen-bit `BusinessBotRights` word); when bit1 is clear
//     the parse instead takes `BusinessBotRights::legacy(can_reply)`;
//   * the device string when bit2, the location string when bit3, the int32
//     date when bit4.
//
// Trap: `store` declares a local `string location_;` that shadows the member
// for the rest of the function. The flag is computed before the shadow from the
// member, but the payload written when bit3 is set is the **empty local**. A
// parsed location string lives in the member, so the next store keeps bit3 but
// rewrites the string as empty; a stored non-empty location never reaches the
// wire with its bytes.
//
// The parse never validates: a zero user id, a wire with bit1 clear and any
// device/location/date bytes round-trip as the store model rebuilds them. There
// is no CHECK, so no abort pair. Unknown flag bits record an error at 4 and
// parsing continues on the declared bits. Fields are private:
// `-fno-access-control` required.
//
// Commands (blank lines and '#' comments skipped):
//   st <user_id> <recipients> <rights-bits> <device> <location> <date>
//   p <wire-hex>
//
// `<recipients>` is `-` (default) or `<5 bits>/<users>/<excluded>` where the
// lists are `-` or comma-separated int64s. `<rights-bits>` is fourteen 0/1
// characters in declaration order. `<device>`/`<location>` are `-` (empty),
// `hex-<bytes>` or plain text.
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> flags=<5 bits> user=<n> rbits=<5 bits> users=<csv|-> excl=<csv|-> rights=<14 bits> device=<hex|-> location=<hex|-> date=<n> restore=<hex>
//
// `flags=` is the store model (bit0 0, bit1 1, bits 2..4 from the members), not
// the raw input word.
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/business_connected_bot_wires_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/business_connected_bot_wires_probe.exe

#include "td/telegram/BusinessConnectedBot.hpp"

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

// `rust/src/script_tokens.rs`'s `parse_name`: plain bytes or `hex-<bytes>`.
string decode_name(Slice token) {
  if (token == "-") {
    return string();
  }
  if (token.size() > 4 && token.substr(0, 4) == "hex-") {
    return decode_hex(token.substr(4));
  }
  return token.str();
}

string render_text(const string &bytes) {
  return bytes.empty() ? string("-") : hex_bytes(bytes);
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

td::BusinessBotRights build_rights(Slice token) {
  if (token.size() != 14) {
    std::fprintf(stderr, "rights want 14 bits\n");
    std::exit(2);
  }
  td::BusinessBotRights rights;
  rights.can_reply_ = token[0] == '1';
  rights.can_read_messages_ = token[1] == '1';
  rights.can_delete_sent_messages_ = token[2] == '1';
  rights.can_delete_received_messages_ = token[3] == '1';
  rights.can_edit_name_ = token[4] == '1';
  rights.can_edit_bio_ = token[5] == '1';
  rights.can_edit_profile_photo_ = token[6] == '1';
  rights.can_edit_username_ = token[7] == '1';
  rights.can_view_gifts_ = token[8] == '1';
  rights.can_sell_gifts_ = token[9] == '1';
  rights.can_change_gift_settings_ = token[10] == '1';
  rights.can_transfer_and_upgrade_gifts_ = token[11] == '1';
  rights.can_transfer_stars_ = token[12] == '1';
  rights.can_manage_stories_ = token[13] == '1';
  return rights;
}

string format_rights(const td::BusinessBotRights &rights) {
  td::uint32 bits = 0;
  const bool flags[14] = {rights.can_reply_,
                          rights.can_read_messages_,
                          rights.can_delete_sent_messages_,
                          rights.can_delete_received_messages_,
                          rights.can_edit_name_,
                          rights.can_edit_bio_,
                          rights.can_edit_profile_photo_,
                          rights.can_edit_username_,
                          rights.can_view_gifts_,
                          rights.can_sell_gifts_,
                          rights.can_change_gift_settings_,
                          rights.can_transfer_and_upgrade_gifts_,
                          rights.can_transfer_stars_,
                          rights.can_manage_stories_};
  for (int i = 0; i < 14; i++) {
    bits |= static_cast<td::uint32>(flags[i]) << i;
  }
  return bits_string(bits, 14);
}

td::BusinessConnectedBot build_bot(const vector<Slice> &tokens) {
  if (tokens.size() != 7) {
    std::fprintf(stderr, "st wants 6 arguments, got %zu\n", tokens.size() - 1);
    std::exit(2);
  }
  td::BusinessConnectedBot bot;
  bot.user_id_ = td::UserId(parse_i64(tokens[1]));
  bot.recipients_ = build_recipients(tokens[2]);
  bot.rights_ = build_rights(tokens[3]);
  bot.device_ = decode_name(tokens[4]);
  bot.location_ = decode_name(tokens[5]);
  bot.date_ = parse_i32(tokens[6]);
  return bot;
}

void parse_and_print(Slice raw) {
  VersionedParser parser{raw};
  td::BusinessConnectedBot bot;
  td::parse(bot, parser);
  parser.fetch_end();
  long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
  auto restore = td::serialize(bot);
  td::uint32 flags = 2 | (static_cast<td::uint32>(!bot.device_.empty()) << 2) |
                     (static_cast<td::uint32>(!bot.location_.empty()) << 3) |
                     (static_cast<td::uint32>(bot.date_ != 0) << 4);
  std::printf(
      "p ok=%d errpos=%lld left=%zu flags=%s user=%lld rbits=%s users=%s excl=%s rights=%s device=%s location=%s "
      "date=%d restore=%s\n",
      static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
      bits_string(flags, 5).c_str(), static_cast<long long>(bot.user_id_.get()),
      format_recipient_bits(bot.recipients_).c_str(), format_user_ids(bot.recipients_.user_ids_).c_str(),
      format_user_ids(bot.recipients_.excluded_user_ids_).c_str(), format_rights(bot.rights_).c_str(),
      render_text(bot.device_).c_str(), render_text(bot.location_).c_str(), bot.date_,
      hex_bytes(restore).c_str());
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: business_connected_bot_wires_probe <script.txt>\n");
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
      auto bytes = td::serialize(build_bot(tokens));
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
