// Oracle for `td/telegram/ChatTheme.{h,cpp}` driven by a script.
// The Gift branch of the file needs a live `Td` (both the wire constructor and
// `get_gift_chat_theme_object` construct `StarGift`/`ThemeSettings` from one),
// so only the drivable half is judged: the static `emoji` factory,
// `is_default`/`is_gift`, `get_chat_theme_object(nullptr)`'s Default/Emoji
// branches, `operator==` and `operator<<`. `add_dependencies` is out of scope
// too, and `store`/`parse` are **blocked** (F477): the template body
// instantiates `StarGift::store/parse`, whose first statement is
// `storer/parser.context()->td().get_actor_unsafe()` (`StarGift.hpp:27`,
// `:221`), and `ThemeSettings` reaches `BackgroundInfo`, which calls
// `BackgroundManager::store_background(BackgroundId, LogEventStorerCalcLength&)`
// -- a non-template signature whose parser side is `LogEventParser`, whose
// constructor calls `G()`. Trigger: compile `td::serialize(ChatTheme)` /
// `td::parse(ChatTheme, TlParser)` with `g++ -fsyntax-only`.
//
// What the .cpp does:
//   * `emoji(string &&)` leaves a Default object when the string is empty,
//     otherwise sets `type_ = Emoji` and moves the bytes in unvalidated;
//   * `is_default`/`is_gift` are the two `type_` comparisons;
//   * `get_chat_theme_object(nullptr)` is nullptr for Default and
//     `chatThemeEmoji(name_)` for Emoji (the Gift branch dereferences `td`);
//   * `operator<<` is `default`, `emoji <bytes>` or the gift's printer;
//   * `operator==` conjoins type, emoji, star_gift, light and dark -- the
//     defaulted StarGift/ThemeSettings compare field by field and need no `Td`.
//
// Every judged observation goes through the public API; the class keeps its
// fields in the implicit private section, so no access-control hack is needed.
//
// Commands (blank lines and '#' comments skipped):
//   ct <emoji-hex>          (payload `-` for the empty string)
//   ctdef
//   eq <emoji-hex>|def ;; <emoji-hex>|def
//
// Output (one line per command):
//   ct default=<0|1> gift=<0|1> print=<hex> obj=null
//   ct default=0 gift=0 print=<hex> obj=<int32 id> oname=<hex>
//   eq eq=<0|1>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/chat_theme_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/chat_theme_probe.exe

#include "td/telegram/ChatTheme.h"
#include "td/telegram/td_api.h"
#include "td/telegram/telegram_api.h"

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

int hex_digit(char c) {
  if (c >= '0' && c <= '9') {
    return c - '0';
  }
  if (c >= 'a' && c <= 'f') {
    return c - 'a' + 10;
  }
  return -1;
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
    int hi = hex_digit(token[i]);
    int lo = hex_digit(token[i + 1]);
    if (hi < 0 || lo < 0) {
      std::fprintf(stderr, "bad hex digit\n");
      std::exit(2);
    }
    result.push_back(static_cast<char>((hi << 4) | lo));
  }
  return result;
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

td::ChatTheme make_theme(Slice token) {
  if (token == "def") {
    return td::ChatTheme();
  }
  return td::ChatTheme::emoji(decode_hex(token));
}

void print_theme(const char *prefix, const td::ChatTheme &theme) {
  td::StringBuilder sb;
  sb << theme;
  auto object = theme.get_chat_theme_object(nullptr);
  std::printf("%s default=%d gift=%d print=%s", prefix, static_cast<int>(theme.is_default()),
              static_cast<int>(theme.is_gift()), render_hex(sb.as_cslice()).c_str());
  if (object == nullptr) {
    std::printf(" obj=null\n");
  } else {
    auto id = static_cast<const td::TlObject &>(*object).get_id();
    auto emoji_theme = td::move_tl_object_as<td::td_api::chatThemeEmoji>(std::move(object));
    std::printf(" obj=%d oname=%s\n", static_cast<int>(id), render_hex(emoji_theme->name_).c_str());
  }
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: chat_theme_probe <script.txt>\n");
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
    if (command == "ct") {
      auto theme = make_theme(tokens[1]);
      print_theme("ct", theme);
    } else if (command == "ctdef") {
      td::ChatTheme theme;
      print_theme("ctdef", theme);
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
      auto lhs = make_theme(tokens[separator - 1]);
      auto rhs = make_theme(tokens[separator + 1]);
      std::printf("eq eq=%d\n", static_cast<int>(lhs == rhs));
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  std::fflush(stdout);
  return 0;
}