// Oracle for `td/telegram/BusinessBotRights.{h,cpp}` driven by a script.
// No `Td`, no actor, no clock: the whole .cpp is a 14-bool value type with two
// constructors (wire `telegram_api::businessBotRights`, td_api
// `td_api::businessBotRights`), `legacy(bool)`, two object builders, `==` and
// `<<`.
//
// The interesting asymmetry is the field mapping:
//   wire `delete_received_messages_` -> internal `can_delete_received_messages_`
//   td_api `can_delete_all_messages_` -> internal `can_delete_received_messages_`
// and `<<` prints `BusinessBotRights` followed by `(name)` for each set flag in
// declaration order.
//
// Commands (blank lines and '#' comments skipped):
//   wire <flags14>            wire object with flags_ = 0
//   wireflags <flags_> <flags14>  same with an explicit `flags_` (ignored)
//   tdc <flags14>             td_api object
//   legacy <0|1>              BusinessBotRights::legacy
//   wirenull                  constructor from a null wire object
//   tdnull                    constructor from a null td_api object
//   eq <flags14> ;; <flags14> operator== between two wire-constructed values
//   st <flags14>              BusinessBotRights::store (the flag word only)
//   p <wire-hex>              BusinessBotRights::parse; prints ok/errpos/left,
//                             the 14 flags and the bytes a re-store emits
//
// `<flags14>` is exactly 14 `0`/`1` characters in declaration order:
//   reply read delete_sent delete_received edit_name edit_bio edit_photo
//   edit_username view_gifts sell_gifts change_gift_settings
//   transfer_and_upgrade transfer_stars manage_stories
//
// Output (one line per command):
//   wire flags=<14> print=<text> td=<id> tdflags=<14> in=<id> inflags=<d> inbools=<14>
// (and the same shape for `wireflags`, `tdc`, `legacy`, `wirenull`, `tdnull`)
//   eq eq=<0|1> a=<14> b=<14>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/business_bot_rights_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/business_bot_rights_probe.exe

#include "td/telegram/BusinessBotRights.h"
#include "td/telegram/BusinessBotRights.hpp"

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

bool parse_flag(Slice token) {
  if (token == "0") {
    return false;
  }
  if (token == "1") {
    return true;
  }
  std::fprintf(stderr, "bad flag\n");
  std::exit(2);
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

// 14 flags from one `0`/`1` string.
struct Flags {
  bool value[14] = {};

  static Flags parse(Slice token) {
    if (token.size() != 14) {
      std::fprintf(stderr, "expected 14 flags\n");
      std::exit(2);
    }
    Flags flags;
    for (size_t i = 0; i < 14; i++) {
      if (token[i] != '0' && token[i] != '1') {
        std::fprintf(stderr, "bad flag\n");
        std::exit(2);
      }
      flags.value[i] = token[i] == '1';
    }
    return flags;
  }

  string render() const {
    string out;
    for (bool flag : value) {
      out.push_back(flag ? '1' : '0');
    }
    return out;
  }
};

td::telegram_api::object_ptr<td::telegram_api::businessBotRights> make_wire(const Flags &flags, td::int32 flags_value) {
  return td::telegram_api::make_object<td::telegram_api::businessBotRights>(
      flags_value, flags.value[0], flags.value[1], flags.value[2], flags.value[3], flags.value[4], flags.value[5],
      flags.value[6], flags.value[7], flags.value[8], flags.value[9], flags.value[10], flags.value[11],
      flags.value[12], flags.value[13]);
}

td::td_api::object_ptr<td::td_api::businessBotRights> make_td(const Flags &flags) {
  return td::td_api::make_object<td::td_api::businessBotRights>(
      flags.value[0], flags.value[1], flags.value[2], flags.value[3], flags.value[4], flags.value[5], flags.value[6],
      flags.value[7], flags.value[8], flags.value[9], flags.value[10], flags.value[11], flags.value[12],
      flags.value[13]);
}

string render_print(const td::BusinessBotRights &rights) {
  td::StringBuilder sb;
  sb << rights;
  return sb.as_cslice().str();
}

// The td_api object builder exposes all 14 internal flags in declaration order.
string td_flags(const td::BusinessBotRights &rights) {
  auto object = rights.get_business_bot_rights_object();
  const td::td_api::Object *base = object.get();
  string out;
  out.push_back(object->can_reply_ ? '1' : '0');
  out.push_back(object->can_read_messages_ ? '1' : '0');
  out.push_back(object->can_delete_sent_messages_ ? '1' : '0');
  out.push_back(object->can_delete_all_messages_ ? '1' : '0');
  out.push_back(object->can_edit_name_ ? '1' : '0');
  out.push_back(object->can_edit_bio_ ? '1' : '0');
  out.push_back(object->can_edit_profile_photo_ ? '1' : '0');
  out.push_back(object->can_edit_username_ ? '1' : '0');
  out.push_back(object->can_view_gifts_and_stars_ ? '1' : '0');
  out.push_back(object->can_sell_gifts_ ? '1' : '0');
  out.push_back(object->can_change_gift_settings_ ? '1' : '0');
  out.push_back(object->can_transfer_and_upgrade_gifts_ ? '1' : '0');
  out.push_back(object->can_transfer_stars_ ? '1' : '0');
  out.push_back(object->can_manage_stories_ ? '1' : '0');
  return out;
}

string input_flags(const td::BusinessBotRights &rights) {
  auto object = rights.get_input_business_bot_rights();
  string out;
  out.push_back(object->reply_ ? '1' : '0');
  out.push_back(object->read_messages_ ? '1' : '0');
  out.push_back(object->delete_sent_messages_ ? '1' : '0');
  out.push_back(object->delete_received_messages_ ? '1' : '0');
  out.push_back(object->edit_name_ ? '1' : '0');
  out.push_back(object->edit_bio_ ? '1' : '0');
  out.push_back(object->edit_profile_photo_ ? '1' : '0');
  out.push_back(object->edit_username_ ? '1' : '0');
  out.push_back(object->view_gifts_ ? '1' : '0');
  out.push_back(object->sell_gifts_ ? '1' : '0');
  out.push_back(object->change_gift_settings_ ? '1' : '0');
  out.push_back(object->transfer_and_upgrade_gifts_ ? '1' : '0');
  out.push_back(object->transfer_stars_ ? '1' : '0');
  out.push_back(object->manage_stories_ ? '1' : '0');
  return out;
}

void print_row(const char *prefix, const Flags &flags, const td::BusinessBotRights &rights) {
  auto td_object = rights.get_business_bot_rights_object();
  auto input_object = rights.get_input_business_bot_rights();
  const td::td_api::Object *td_base = td_object.get();
  const td::telegram_api::Object *input_base = input_object.get();
  std::printf("%s flags=%s print=%s td=%d tdflags=%s in=%d inflags=%d inbools=%s\n", prefix,
              flags.render().c_str(), render_print(rights).c_str(), static_cast<int>(td_base->get_id()),
              td_flags(rights).c_str(), static_cast<int>(input_base->get_id()),
              static_cast<int>(input_object->flags_), input_flags(rights).c_str());
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: business_bot_rights_probe <script.txt>\n");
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
      auto flags = Flags::parse(tokens[1]);
      auto wire = make_wire(flags, 0);
      td::BusinessBotRights rights(wire);
      print_row("wire", flags, rights);
    } else if (command == "wireflags") {
      auto value = static_cast<td::int32>(parse_i64(tokens[1]));
      auto flags = Flags::parse(tokens[2]);
      auto wire = make_wire(flags, value);
      td::BusinessBotRights rights(wire);
      print_row("wireflags", flags, rights);
    } else if (command == "tdc") {
      auto flags = Flags::parse(tokens[1]);
      auto td_object = make_td(flags);
      td::BusinessBotRights rights(td_object);
      print_row("tdc", flags, rights);
    } else if (command == "legacy") {
      Flags flags;
      bool can_reply = parse_flag(tokens[1]);
      flags.value[0] = can_reply;
      auto rights = td::BusinessBotRights::legacy(can_reply);
      print_row("legacy", flags, rights);
    } else if (command == "wirenull") {
      Flags flags;
      td::telegram_api::object_ptr<td::telegram_api::businessBotRights> wire;
      td::BusinessBotRights rights(wire);
      print_row("wirenull", flags, rights);
    } else if (command == "tdnull") {
      Flags flags;
      td::td_api::object_ptr<td::td_api::businessBotRights> td_object;
      td::BusinessBotRights rights(td_object);
      print_row("tdnull", flags, rights);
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
      auto lhs_flags = Flags::parse(tokens[separator - 1]);
      auto rhs_flags = Flags::parse(tokens[separator + 1]);
      auto lhs_wire = make_wire(lhs_flags, 0);
      auto rhs_wire = make_wire(rhs_flags, 0);
      td::BusinessBotRights lhs(lhs_wire);
      td::BusinessBotRights rhs(rhs_wire);
      std::printf("eq eq=%d a=%s b=%s\n", static_cast<int>(lhs == rhs), lhs_flags.render().c_str(),
                  rhs_flags.render().c_str());
    } else if (command == "st") {
      auto flags = Flags::parse(tokens[1]);
      auto wire = make_wire(flags, 0);
      td::BusinessBotRights rights(wire);
      auto bytes = td::serialize(rights);
      std::printf("st flags=%s len=%zu bytes=%s\n", flags.render().c_str(), bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      auto raw = decode_hex(tokens[1]);
      td::TlParser parser{Slice(raw)};
      td::BusinessBotRights rights;
      td::parse(rights, parser);
      parser.fetch_end();
      long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
      auto restore = td::serialize(rights);
      std::printf("p ok=%d errpos=%lld left=%zu flags=%s restore=%s\n",
                  static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
                  td_flags(rights).c_str(), hex_bytes(restore).c_str());
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  std::fflush(stdout);
  return 0;
}