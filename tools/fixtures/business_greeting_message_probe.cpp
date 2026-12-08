// Oracle for `td/telegram/BusinessGreetingMessage.{h,cpp}` driven by a script.
// No `Td`, no actor, no clock for the judged half: the two constructors,
// `is_valid`/`is_empty`, `operator==` and `operator<<`. The object builders and
// `get_input_business_greeting_message` need a live `Td`, and `add_dependencies`
// only touches the private user set of `Dependencies` -- all out of scope.
//
// What the .cpp does:
//   * the wire constructor copies the shortcut id and recipients through the
//     plain `businessRecipients` overload, then clamps
//     `no_activity_days_ / 7 * 7` into `[7, 28]` (C++ truncating division, so
//     -8 -> -7 -> 7 and 35 -> 28);
//   * the td_api constructor rejects (leaving a fully default object) any
//     `inactivity_days` outside {7,14,21,28}, otherwise copies the shortcut,
//     recipients (`allow_excluded = false`) and days;
//   * `is_valid` is `quick_reply_shortcut_id.is_server()`, i.e.
//     `0 < id <= 1999999999`; `is_empty` negates it;
//   * `operator<<` is `greeting message <shortcut> <recipients> after <days>
//     inactivity days`, with the shortcut printed as `shortcut <id>`.
//
// Commands (blank lines and '#' comments skipped):
//   wire <shortcut> <users> <flags5> <days>
//   td <shortcut> <chat_ids> <flags5> <days>
//   tdnull
//   eq <shortcut>:<users>:<flags5>:<days> ;; <same>
//
// `<users>` / `<chat_ids>` are comma-separated int64, `-` for empty;
// `<flags5>` is existing/new/contacts/non_contacts/exclude_selected as 0/1.
//
// Output (one line per command):
//   wire valid=<0|1> empty=<0|1> shortcut=<d> recips=<hex> days=<d> print=<hex>
//   (same for td / tdnull, with the command name as prefix)
//   eq eq=<0|1> a=<hex> b=<hex> adays=<d> bdays=<d>
//
// The wire class has only a `TlBufferParser` constructor, so the probe fetches
// an all-default object from a hand-built TL buffer (int32 shortcut, the
// `businessRecipients` constructor id with flags 0, int32 days) and then
// assigns the public fields; nothing under test is parsed.
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/business_greeting_message_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/business_greeting_message_probe.exe

#include "td/telegram/BusinessRecipients.h"
#include "td/telegram/QuickReplyShortcutId.h"
#include "td/telegram/td_api.h"
#include "td/telegram/telegram_api.h"

#include "td/tl/tl_object_parse.h"
#include "td/utils/Slice.h"
#include "td/utils/StringBuilder.h"
#include "td/utils/buffer.h"
#include "td/utils/common.h"
#include "td/utils/misc.h"
#include "td/utils/tl_parsers.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <string>
#include <vector>

#define private public
#include "td/telegram/BusinessGreetingMessage.h"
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

td::telegram_api::object_ptr<td::telegram_api::businessRecipients> make_wire_recipients(
    const vector<td::int64> &users, const Flags5 &flags) {
  auto recipients = td::telegram_api::make_object<td::telegram_api::businessRecipients>();
  recipients->flags_ = 0;
  recipients->existing_chats_ = flags.existing_chats;
  recipients->new_chats_ = flags.new_chats;
  recipients->contacts_ = flags.contacts;
  recipients->non_contacts_ = flags.non_contacts;
  recipients->exclude_selected_ = flags.exclude_selected;
  recipients->users_ = users;
  return recipients;
}

td::td_api::object_ptr<td::td_api::businessRecipients> make_td_recipients(const vector<td::int64> &chat_ids,
                                                                         const Flags5 &flags) {
  auto chat_ids_copy = chat_ids;
  return td::td_api::make_object<td::td_api::businessRecipients>(
      std::move(chat_ids_copy), vector<td::td_api::int53>(), flags.existing_chats, flags.new_chats, flags.contacts,
      flags.non_contacts, flags.exclude_selected);
}

// `businessGreetingMessage` has only the `TlBufferParser` constructor; fetch an
// all-default object from a hand-built TL buffer and then write the fields.
td::telegram_api::object_ptr<td::telegram_api::businessGreetingMessage> make_wire_greeting(
    td::int32 shortcut_id, td::telegram_api::object_ptr<td::telegram_api::businessRecipients> &&recipients,
    td::int32 days) {
  std::string raw;
  auto put = [&raw](td::int32 value) { raw.append(reinterpret_cast<const char *>(&value), 4); };
  put(0);           // shortcut_id_
  put(554733559);   // businessRecipients constructor id
  put(0);           // its flags: no bools, no users
  put(0);           // no_activity_days_
  td::BufferSlice buffer(raw);
  td::TlBufferParser parser(&buffer);
  auto greeting = td::telegram_api::businessGreetingMessage::fetch(parser);
  if (parser.get_error() != nullptr || greeting == nullptr) {
    std::fprintf(stderr, "cannot build businessGreetingMessage\n");
    std::exit(2);
  }
  greeting->shortcut_id_ = shortcut_id;
  greeting->recipients_ = std::move(recipients);
  greeting->no_activity_days_ = days;
  return greeting;
}

string render_print(const td::BusinessGreetingMessage &message) {
  td::StringBuilder sb;
  sb << message;
  return sb.as_cslice().str();
}

string render_recipients(const td::BusinessGreetingMessage &message) {
  td::StringBuilder sb;
  sb << message.recipients_;
  return sb.as_cslice().str();
}

void print_row(const char *prefix, const td::BusinessGreetingMessage &message) {
  std::printf("%s valid=%d empty=%d shortcut=%d recips=%s days=%d print=%s\n", prefix,
              static_cast<int>(message.is_valid()), static_cast<int>(message.is_empty()),
              static_cast<int>(message.shortcut_id_.get()), render_hex(render_recipients(message)).c_str(),
              static_cast<int>(message.inactivity_days_), render_hex(render_print(message)).c_str());
}

td::BusinessGreetingMessage make_wire_message(Slice shortcut, Slice users, Slice flags5, Slice days) {
  auto greeting = make_wire_greeting(static_cast<td::int32>(parse_i64(shortcut)),
                                     make_wire_recipients(parse_i64_csv(users), Flags5::parse(flags5)),
                                     static_cast<td::int32>(parse_i64(days)));
  return td::BusinessGreetingMessage(std::move(greeting));
}

td::BusinessGreetingMessage make_td_message(Slice shortcut, Slice chat_ids, Slice flags5, Slice days) {
  auto object = td::td_api::make_object<td::td_api::businessGreetingMessageSettings>(
      static_cast<td::int32>(parse_i64(shortcut)),
      make_td_recipients(parse_i64_csv(chat_ids), Flags5::parse(flags5)), static_cast<td::int32>(parse_i64(days)));
  return td::BusinessGreetingMessage(std::move(object));
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: business_greeting_message_probe <script.txt>\n");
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
      auto message = make_wire_message(tokens[1], tokens[2], tokens[3], tokens[4]);
      print_row("wire", message);
    } else if (command == "td") {
      auto message = make_td_message(tokens[1], tokens[2], tokens[3], tokens[4]);
      print_row("td", message);
    } else if (command == "tdnull") {
      td::td_api::object_ptr<td::td_api::businessGreetingMessageSettings> object;
      td::BusinessGreetingMessage message(std::move(object));
      print_row("tdnull", message);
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
        if (parts.size() != 4) {
          std::fprintf(stderr, "eq spec needs 4 colon parts\n");
          std::exit(2);
        }
        return make_wire_message(parts[0], parts[1], parts[2], parts[3]);
      };
      auto lhs = parse_spec(tokens[separator - 1]);
      auto rhs = parse_spec(tokens[separator + 1]);
      std::printf("eq eq=%d a=%s b=%s adays=%d bdays=%d\n", static_cast<int>(lhs == rhs),
                  render_hex(render_print(lhs)).c_str(), render_hex(render_print(rhs)).c_str(),
                  static_cast<int>(lhs.inactivity_days_), static_cast<int>(rhs.inactivity_days_));
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  std::fflush(stdout);
  return 0;
}