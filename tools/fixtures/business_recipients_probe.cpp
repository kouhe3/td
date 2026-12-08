// Oracle for `td/telegram/BusinessRecipients.{h,cpp}` (127 lines), driven by a
// script. No `Td`, no actor, no network -- the two `Td *` getters are out of
// reach here, so the measured face is:
//
//   * `BusinessRecipients(telegram_api::businessRecipients)`: `user_ids_` is
//     `UserId::get_user_ids(users_, true)` -- only `0 < id <= 2^40 - 1` pass,
//     **no dedupe and no sorting**, the order is the wire order; the four
//     switches and `exclude_selected_` are copied; `excluded_user_ids_` stays
//     empty (the wire type has no excluded list);
//   * `BusinessRecipients(telegram_api::businessBotRecipients)`: the same for
//     `users_`, plus `exclude_users_` through the same filter into
//     `excluded_user_ids_`;
//   * `BusinessRecipients(td_api::businessRecipients, bool allow_excluded)`:
//     `chat_ids_` are dialog ids, and only `DialogType::User`
//     (`0 < id <= 2^40 - 1`) is kept, so a chat id (`< 0`, magnitude
//     `<= 999999999999`), a channel id (`<= -1000000000000`) and a secret chat
//     id (`<= -2000000000000`) are silently dropped; the excluded list is read
//     **only when `allow_excluded`**, and is then appended to the tail of
//     `user_ids_` (order preserved) and cleared when `exclude_selected_` is
//     set, else it stays in `excluded_user_ids_` (never printed);
//   * `operator<<`: `received by [all private chats except ]{user 1, user 2}
//     [, contacts ][, non-contacts ][, existing chats ][, new chats ]` -- one
//     leading space before each clause, a trailing space after each clause, so
//     two adjacent clauses read `, contacts , non-contacts `; `excluded_user_ids_`
//     is not printed at all;
//   * `operator==`: all seven members, `excluded_user_ids_` included, so two
//     objects with the same print text can still be unequal.
//
// BLOCKED (no public accessor, needs a live Td): `get_business_recipients_object`
// (`CHECK(td->dialog_manager_->have_dialog_force(...))` after
// `force_create_dialog`), `get_input_business_recipients` /
// `get_input_business_bot_recipients` (`UserManager::get_input_users_force`)
// and `add_dependencies` (private, reached only from `Td`); none is measured.
//
// Commands (stdin via a script file, one command per line; `#` and blank lines
// are skipped):
//   wire <users> <existing> <new> <contacts> <non_contacts> <exclude_selected>
//       build from `telegram_api::businessRecipients` (`users_` is a comma list
//       of int64, `-` for the empty list)
//   bot <users> <excluded_users> <existing> <new> <contacts> <non_contacts>
//       <exclude_selected>
//       build from `telegram_api::businessBotRecipients`
//   td <chat_ids> <excluded_chat_ids> <allow_excluded> <existing> <new>
//      <contacts> <non_contacts> <exclude_selected>
//       build from `td_api::businessRecipients` (dialog ids, not user ids)
//   eqw <6> <6>   equality of two `wire` builds
//   eqb <7> <7>   equality of two `bot` builds
//   eqt <8> <8>   equality of two `td` builds
//   eqwb <6 wire> <7 bot>   equality across the two kinds
//   st <users> <excluded_users> <existing> <new> <contacts> <non_contacts>
//      <exclude_selected>     the `bot` build, serialized
//   p <wire-hex>             parse; prints ok/errpos/left, the print text and
//                            the excluded list (invisible in the print)
//
// Output (one line per command, stdout only):
//   br src=wire|bot|td print=<hex>
//       `<hex>` is the `operator<<` text, so the leading/trailing spaces of the
//       clause grammar stay visible (`-` would hide a trailing space)
//   eq=<0|1> ne=<0|1>
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> print=<hex> excl=<id,...|->
//
// Build from the repo root against a configured C:/projects/td/.td-build (the library
// group `dialog_administrator_probe.cpp` documents):
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/business_recipients_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/tdutils/libtdutils.a
//   C:/projects/td/.td-build/tdactor/libtdactor.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/business_recipients_probe.exe

#include "td/telegram/BusinessRecipients.h"
#include "td/telegram/BusinessRecipients.hpp"
#include "td/telegram/Version.h"

#include "td/telegram/td_api.h"
#include "td/telegram/telegram_api.h"

#include "td/utils/Slice.h"
#include "td/utils/StringBuilder.h"
#include "td/utils/misc.h"
#include "td/utils/tl_helpers.h"
#include "td/utils/tl_parsers.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <string>
#include <vector>

using td::Slice;

namespace {

// `LogEventParser` without the `Global` context: `UserId::parse` needs
// `version()` to pick the 8-byte branch, and the log-event storers write
// `Version::Next - 1` ahead of the payload.
struct VersionedParser : td::TlParser {
  using td::TlParser::TlParser;
  td::int32 version() const {
    return static_cast<td::int32>(td::Version::Next) - 1;
  }
};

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

// strtoll, not to_integer: the corpus carries INT64_MIN/MAX and 2^40.
td::int64 parse_i64(Slice token) {
  std::string text = token.str();
  errno = 0;
  char *end = nullptr;
  long long value = std::strtoll(text.c_str(), &end, 10);
  if (end == text.c_str() || *end != '\0') {
    std::fprintf(stderr, "bad integer token\n");
    std::exit(2);
  }
  return static_cast<td::int64>(value);
}

// A comma-separated int64 list; `-` is the empty list.
std::vector<td::int64> parse_i64_list(Slice token) {
  std::vector<td::int64> result;
  if (token == "-") {
    return result;
  }
  while (true) {
    size_t comma = 0;
    while (comma < token.size() && token[comma] != ',') {
      comma++;
    }
    result.push_back(parse_i64(token.substr(0, comma)));
    if (comma == token.size()) {
      return result;
    }
    token.remove_prefix(comma + 1);
  }
}

bool parse_flag(Slice token) {
  return token == "1";
}

void require_token_count(const std::vector<Slice> &tokens, size_t expected) {
  if (tokens.size() != expected) {
    std::fprintf(stderr, "command %s wants %zu tokens, got %zu\n", tokens[0].str().c_str(), expected, tokens.size());
    std::exit(2);
  }
}

std::string decode_hex(Slice token) {
  if (token == "-") {
    return std::string();
  }
  if (token.size() % 2 != 0) {
    std::fprintf(stderr, "odd-length hex token\n");
    std::exit(2);
  }
  std::string result;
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

std::string hex_bytes(const std::string &bytes) {
  static const char *digits = "0123456789abcdef";
  std::string result;
  result.reserve(bytes.size() * 2);
  for (auto byte : bytes) {
    auto value = static_cast<unsigned char>(byte);
    result.push_back(digits[value >> 4]);
    result.push_back(digits[value & 15]);
  }
  return result;
}

td::BusinessRecipients build_wire(const std::vector<Slice> &tokens, size_t base) {
  auto wire = td::telegram_api::make_object<td::telegram_api::businessRecipients>();
  wire->users_ = parse_i64_list(tokens[base]);
  wire->existing_chats_ = parse_flag(tokens[base + 1]);
  wire->new_chats_ = parse_flag(tokens[base + 2]);
  wire->contacts_ = parse_flag(tokens[base + 3]);
  wire->non_contacts_ = parse_flag(tokens[base + 4]);
  wire->exclude_selected_ = parse_flag(tokens[base + 5]);
  return td::BusinessRecipients(std::move(wire));
}

td::BusinessRecipients build_bot(const std::vector<Slice> &tokens, size_t base) {
  auto wire = td::telegram_api::make_object<td::telegram_api::businessBotRecipients>();
  wire->users_ = parse_i64_list(tokens[base]);
  wire->exclude_users_ = parse_i64_list(tokens[base + 1]);
  wire->existing_chats_ = parse_flag(tokens[base + 2]);
  wire->new_chats_ = parse_flag(tokens[base + 3]);
  wire->contacts_ = parse_flag(tokens[base + 4]);
  wire->non_contacts_ = parse_flag(tokens[base + 5]);
  wire->exclude_selected_ = parse_flag(tokens[base + 6]);
  return td::BusinessRecipients(std::move(wire));
}

td::BusinessRecipients build_td(const std::vector<Slice> &tokens, size_t base) {
  auto object = td::td_api::make_object<td::td_api::businessRecipients>();
  object->chat_ids_ = parse_i64_list(tokens[base]);
  object->excluded_chat_ids_ = parse_i64_list(tokens[base + 1]);
  object->select_existing_chats_ = parse_flag(tokens[base + 3]);
  object->select_new_chats_ = parse_flag(tokens[base + 4]);
  object->select_contacts_ = parse_flag(tokens[base + 5]);
  object->select_non_contacts_ = parse_flag(tokens[base + 6]);
  object->exclude_selected_ = parse_flag(tokens[base + 7]);
  return td::BusinessRecipients(std::move(object), parse_flag(tokens[base + 2]));
}

std::string render(const td::BusinessRecipients &recipients) {
  td::StringBuilder sb;
  sb << recipients;
  return sb.as_cslice().str();
}

void print_recipients(const char *src, const td::BusinessRecipients &recipients) {
  std::string text = render(recipients);
  std::printf("br src=%s print=%s\n", src, hex_bytes(text).c_str());
}

void print_equality(const td::BusinessRecipients &left, const td::BusinessRecipients &right) {
  std::printf("eq=%d ne=%d\n", static_cast<int>(left == right), static_cast<int>(left != right));
}

std::string render_ids(const std::vector<td::UserId> &ids) {
  if (ids.empty()) {
    return "-";
  }
  std::string out;
  for (const auto &id : ids) {
    if (!out.empty()) {
      out.push_back(',');
    }
    out += std::to_string(static_cast<long long>(id.get()));
  }
  return out;
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: business_recipients_probe <script.txt>\n");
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
      require_token_count(tokens, 7);
      print_recipients("wire", build_wire(tokens, 1));
    } else if (command == "bot") {
      require_token_count(tokens, 8);
      print_recipients("bot", build_bot(tokens, 1));
    } else if (command == "td") {
      require_token_count(tokens, 9);
      print_recipients("td", build_td(tokens, 1));
    } else if (command == "eqw") {
      require_token_count(tokens, 13);
      print_equality(build_wire(tokens, 1), build_wire(tokens, 7));
    } else if (command == "eqb") {
      require_token_count(tokens, 15);
      print_equality(build_bot(tokens, 1), build_bot(tokens, 8));
    } else if (command == "eqt") {
      require_token_count(tokens, 17);
      print_equality(build_td(tokens, 1), build_td(tokens, 9));
    } else if (command == "eqwb") {
      require_token_count(tokens, 14);
      print_equality(build_wire(tokens, 1), build_bot(tokens, 7));
    } else if (command == "st") {
      require_token_count(tokens, 8);
      auto recipients = build_bot(tokens, 1);
      auto bytes = td::serialize(recipients);
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      require_token_count(tokens, 2);
      auto raw = decode_hex(tokens[1]);
      VersionedParser parser{td::Slice(raw)};
      td::BusinessRecipients recipients;
      td::parse(recipients, parser);
      parser.fetch_end();
      long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
      std::printf("p ok=%d errpos=%lld left=%zu print=%s excl=%s\n",
                  static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
                  hex_bytes(render(recipients)).c_str(), render_ids(recipients.excluded_user_ids_).c_str());
    } else {
      std::fprintf(stderr, "unknown command %s\n", command.str().c_str());
      return 2;
    }
  }
  return 0;
}