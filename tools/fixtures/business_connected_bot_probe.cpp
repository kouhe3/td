// Oracle for `td/telegram/BusinessConnectedBot.{h,cpp}` driven by a script.
// No `Td`, no actor, no clock for the judged half: the two constructors,
// `is_valid`, `operator==` and `operator<<`. The two object builders need a
// real `Td` (user ids are turned into `user` objects), so they are out of
// scope.
//
// What the .cpp does:
//   * the wire constructor `CHECK`s the pointer, copies the bot id verbatim
//     (`UserId` without validation), builds `BusinessRecipients` from the
//     `businessBotRecipients` overload (users + exclude_users + five switches),
//     `BusinessBotRights` from the wire overload, and copies `device_`,
//     `location_`, `date_`;
//   * the td_api constructor maps `chat_ids`/`excluded_chat_ids` through
//     `DialogId` (User only) with `allow_excluded = true`, reads rights from the
//     td_api overload, and leaves device/location/date at their defaults;
//   * `is_valid` is `user_id_.is_valid()` (`0 < id <= 2^40 - 1`);
//   * `operator<<` is `connected bot <user N> <recipients>` + ` with ` +
//     the rights print -- device, location and date are NOT printed;
//   * `operator==` compares all six fields, so two bots can be unequal while
//     printing the same text.
//
// Commands (blank lines and '#' comments skipped):
//   wire <bot> <users> <exusers> <flags5> <rights14> <device-hex> <location-hex> <date>
//   td <bot> <chatids> <exchatids> <flags5> <rights14>
//   tdnull
//   def
//   eq <bot>:<users>:<exusers>:<flags5>:<rights14>:<device>:<location>:<date> ;; <same>
//   --check wirenull           wire constructor with a null pointer (CHECK)
//
// `<users>` / `<chatids>` are comma-separated int64, `-` for empty.
// `<flags5>` is existing/new/contacts/non_contacts/exclude_selected as 0/1.
// `<rights14>` is BusinessBotRights order. Strings in the output are hex; empty
// is `-`.
//
// Output:
//   wire valid=<0|1> user=<d> recips=<hex> rights=<hex> device=<hex|-> location=<hex|-> date=<d> print=<hex>
//   (same for td / tdnull / def, with the command name as prefix)
//   eq eq=<0|1> a=<hex> b=<hex> adate=<d> bdate=<d> adevice=<hex|-> bdevice=<hex|->
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/business_connected_bot_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/business_connected_bot_probe.exe

#include "td/telegram/BusinessBotRights.h"
#include "td/telegram/BusinessRecipients.h"
#include "td/telegram/td_api.h"
#include "td/telegram/telegram_api.h"
#include "td/telegram/UserId.h"

#include "td/utils/Slice.h"
#include "td/utils/StringBuilder.h"
#include "td/utils/common.h"
#include "td/utils/misc.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <string>
#include <vector>

#define private public
#include "td/telegram/BusinessConnectedBot.h"
#undef private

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

Slice trim_line(Slice line) {
  while (!line.empty() && (line.back() == '\r' || line.back() == ' ' || line.back() == '\t')) {
    line.remove_suffix(1);
  }
  while (!line.empty() && (line[0] == ' ' || line[0] == '\t')) {
    line.remove_prefix(1);
  }
  return line;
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

td::int64 parse_i64(Slice token) {
  std::string text = token.str();
  char *end = nullptr;
  long long value = std::strtoll(text.c_str(), &end, 10);
  if (end == text.c_str() || *end != '\0') {
    std::fprintf(stderr, "bad integer\n");
    std::exit(2);
  }
  return value;
}

vector<td::int64> parse_i64_csv(Slice token) {
  vector<td::int64> result;
  if (token == "-") {
    return result;
  }
  for (auto part : td::full_split(token, ',')) {
    result.push_back(parse_i64(part));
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
  if (c >= 'A' && c <= 'F') {
    return c - 'A' + 10;
  }
  std::fprintf(stderr, "bad hex\n");
  std::exit(2);
  return 0;
}

std::string parse_hex(Slice token) {
  if (token == "-" || token.empty()) {
    return std::string();
  }
  if (token.size() % 2 != 0) {
    std::fprintf(stderr, "odd hex\n");
    std::exit(2);
  }
  std::string out;
  for (size_t i = 0; i < token.size(); i += 2) {
    out.push_back(static_cast<char>((hex_digit(token[i]) << 4) | hex_digit(token[i + 1])));
  }
  return out;
}

std::string render_hex(Slice data) {
  if (data.empty()) {
    return "-";
  }
  static const char *digits = "0123456789abcdef";
  std::string out;
  for (auto c : data) {
    auto byte = static_cast<unsigned char>(c);
    out.push_back(digits[byte >> 4]);
    out.push_back(digits[byte & 15]);
  }
  return out;
}

struct Flags5 {
  bool existing_chats = false;
  bool new_chats = false;
  bool contacts = false;
  bool non_contacts = false;
  bool exclude_selected = false;

  static Flags5 parse(Slice token) {
    if (token.size() != 5) {
      std::fprintf(stderr, "expected 5 flags\n");
      std::exit(2);
    }
    Flags5 flags;
    flags.existing_chats = token[0] == '1';
    flags.new_chats = token[1] == '1';
    flags.contacts = token[2] == '1';
    flags.non_contacts = token[3] == '1';
    flags.exclude_selected = token[4] == '1';
    return flags;
  }
};

struct Flags14 {
  bool value[14] = {};

  static Flags14 parse(Slice token) {
    if (token.size() != 14) {
      std::fprintf(stderr, "expected 14 flags\n");
      std::exit(2);
    }
    Flags14 flags;
    for (size_t i = 0; i < 14; i++) {
      flags.value[i] = token[i] == '1';
    }
    return flags;
  }
};

td::telegram_api::object_ptr<td::telegram_api::businessBotRights> make_wire_rights(const Flags14 &flags) {
  return td::telegram_api::make_object<td::telegram_api::businessBotRights>(
      0, flags.value[0], flags.value[1], flags.value[2], flags.value[3], flags.value[4], flags.value[5],
      flags.value[6], flags.value[7], flags.value[8], flags.value[9], flags.value[10], flags.value[11],
      flags.value[12], flags.value[13]);
}

td::td_api::object_ptr<td::td_api::businessBotRights> make_td_rights(const Flags14 &flags) {
  return td::td_api::make_object<td::td_api::businessBotRights>(
      flags.value[0], flags.value[1], flags.value[2], flags.value[3], flags.value[4], flags.value[5],
      flags.value[6], flags.value[7], flags.value[8], flags.value[9], flags.value[10], flags.value[11],
      flags.value[12], flags.value[13]);
}

td::telegram_api::object_ptr<td::telegram_api::businessBotRecipients> make_bot_recipients(
    const vector<td::int64> &users, const vector<td::int64> &exclude_users, const Flags5 &flags) {
  auto recipients = td::telegram_api::make_object<td::telegram_api::businessBotRecipients>();
  recipients->flags_ = 0;
  recipients->existing_chats_ = flags.existing_chats;
  recipients->new_chats_ = flags.new_chats;
  recipients->contacts_ = flags.contacts;
  recipients->non_contacts_ = flags.non_contacts;
  recipients->exclude_selected_ = flags.exclude_selected;
  recipients->users_ = users;
  recipients->exclude_users_ = exclude_users;
  return recipients;
}

td::td_api::object_ptr<td::td_api::businessRecipients> make_td_recipients(
    const vector<td::int64> &chat_ids, const vector<td::int64> &excluded_chat_ids, const Flags5 &flags) {
  auto chat_ids_copy = chat_ids;
  auto excluded_copy = excluded_chat_ids;
  return td::td_api::make_object<td::td_api::businessRecipients>(
      std::move(chat_ids_copy), std::move(excluded_copy), flags.existing_chats, flags.new_chats, flags.contacts,
      flags.non_contacts, flags.exclude_selected);
}

string render_print(const td::BusinessConnectedBot &bot) {
  td::StringBuilder sb;
  sb << bot;
  return sb.as_cslice().str();
}

string render_recipients(const td::BusinessConnectedBot &bot) {
  td::StringBuilder sb;
  sb << bot.recipients_;
  return sb.as_cslice().str();
}

string render_rights(const td::BusinessConnectedBot &bot) {
  td::StringBuilder sb;
  sb << bot.rights_;
  return sb.as_cslice().str();
}

void print_row(const char *prefix, const td::BusinessConnectedBot &bot) {
  std::printf("%s valid=%d user=%lld recips=%s rights=%s device=%s location=%s date=%d print=%s\n", prefix,
              static_cast<int>(bot.is_valid()), static_cast<long long>(bot.user_id_.get()),
              render_hex(render_recipients(bot)).c_str(), render_hex(render_rights(bot)).c_str(),
              render_hex(bot.device_).c_str(), render_hex(bot.location_).c_str(), static_cast<int>(bot.date_),
              render_hex(render_print(bot)).c_str());
}

td::BusinessConnectedBot make_wire_bot(Slice bot_id, Slice users, Slice exusers, Slice flags5, Slice rights14,
                                       Slice device, Slice location, Slice date) {
  auto object = td::telegram_api::make_object<td::telegram_api::connectedBot>();
  object->flags_ = 0;
  object->bot_id_ = parse_i64(bot_id);
  object->recipients_ = make_bot_recipients(parse_i64_csv(users), parse_i64_csv(exusers), Flags5::parse(flags5));
  object->rights_ = make_wire_rights(Flags14::parse(rights14));
  object->device_ = parse_hex(device);
  object->location_ = parse_hex(location);
  object->date_ = static_cast<td::int32>(parse_i64(date));
  return td::BusinessConnectedBot(std::move(object));
}

td::BusinessConnectedBot make_td_bot(Slice bot_id, Slice chat_ids, Slice excluded_chat_ids, Slice flags5,
                                     Slice rights14) {
  auto rights = make_td_rights(Flags14::parse(rights14));
  auto recipients = make_td_recipients(parse_i64_csv(chat_ids), parse_i64_csv(excluded_chat_ids), Flags5::parse(flags5));
  auto object = td::td_api::make_object<td::td_api::businessConnectedBot>(parse_i64(bot_id), std::move(recipients),
                                                                         std::move(rights));
  return td::BusinessConnectedBot(std::move(object));
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc == 3 && std::strcmp(argv[1], "--check") == 0) {
    Slice check_case(argv[2]);
    if (check_case == "wirenull") {
      std::printf("before=wirenull\n");
      std::fflush(stdout);
      td::telegram_api::object_ptr<td::telegram_api::connectedBot> object;
      td::BusinessConnectedBot bot(std::move(object));
      std::printf("after=1\n");
      return 0;
    }
    std::fprintf(stderr, "unknown check case\n");
    return 2;
  }

  if (argc != 2) {
    std::fprintf(stderr, "usage: business_connected_bot_probe <script.txt>\n");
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
    if (command == "wire") {
      auto bot = make_wire_bot(tokens[1], tokens[2], tokens[3], tokens[4], tokens[5], tokens[6], tokens[7], tokens[8]);
      print_row("wire", bot);
    } else if (command == "td") {
      auto bot = make_td_bot(tokens[1], tokens[2], tokens[3], tokens[4], tokens[5]);
      print_row("td", bot);
    } else if (command == "tdnull") {
      td::td_api::object_ptr<td::td_api::businessConnectedBot> object;
      td::BusinessConnectedBot bot(std::move(object));
      print_row("tdnull", bot);
    } else if (command == "def") {
      td::BusinessConnectedBot bot;
      print_row("def", bot);
    } else if (command == "eq") {
      size_t separator = tokens.size();
      for (size_t i = 1; i < tokens.size(); i++) {
        if (tokens[i] == ";;") {
          separator = i;
          break;
        }
      }
      if (separator == tokens.size()) {
        std::fprintf(stderr, "eq needs a ;; separator\n");
        return 2;
      }
      auto parse_spec = [](Slice spec) {
        auto parts = td::full_split(spec, ':');
        if (parts.size() != 8) {
          std::fprintf(stderr, "eq spec needs 8 colon parts\n");
          std::exit(2);
        }
        return make_wire_bot(parts[0], parts[1], parts[2], parts[3], parts[4], parts[5], parts[6], parts[7]);
      };
      auto lhs = parse_spec(tokens[separator - 1]);
      auto rhs = parse_spec(tokens[separator + 1]);
      std::printf("eq eq=%d a=%s b=%s adate=%d bdate=%d adevice=%s bdevice=%s aloc=%s bloc=%s\n",
                  static_cast<int>(lhs == rhs), render_hex(render_print(lhs)).c_str(),
                  render_hex(render_print(rhs)).c_str(), static_cast<int>(lhs.date_), static_cast<int>(rhs.date_),
                  render_hex(lhs.device_).c_str(), render_hex(rhs.device_).c_str(),
                  render_hex(lhs.location_).c_str(), render_hex(rhs.location_).c_str());
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  std::fflush(stdout);
  return 0;
}