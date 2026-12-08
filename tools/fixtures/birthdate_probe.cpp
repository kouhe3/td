// Oracle for `td/telegram/Birthdate.{h,cpp}`, driven by a script:
//
//   birthdate_probe <script.txt>
//
// Commands:
//   `td <day> <month> <year>`             build from `td_api::birthdate`;
//   `api <flags> <day> <month> <year>`    build from `telegram_api::birthday`,
//                                         whose `flags_` the constructor ignores;
//   `empty`                               the default constructor;
//   `nulltd` / `nullapi`                  a null `object_ptr` into either
//                                         constructor;
//   `eqtd <d1> <m1> <y1> <d2> <m2> <y2>`  equality of two `td`-built values;
//   `eqta <f1> <d1> <m1> <y1> <f2> <d2> <m2> <y2>`
//                                         equality of a `td`-built and an
//                                         `api`-built value.
//
// Each construction prints one line:
//
//   bd src=<td|api|empty|nulltd|nullapi> empty=<0|1> obj=<null|d.m.y>
//      in=flags:<n>:<d>.<m>.<y> print=<hex of the operator<< text, `-` if empty>
//
// `obj` is read back through `get_birthdate_object()`, `in` through
// `get_input_birthday()` (`<n>` is that object's `flags_`, so it carries
// `YEAR_MASK` exactly when the *stored* year is non-zero).
//
// Build:
//
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/birthdate_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/tdutils/libtdutils.a
//   C:/projects/td/.td-build/tdactor/libtdactor.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/birthdate_probe.exe
//
// Facts this probe encodes (docs/facts.md F411): `init` clamps a year outside
// `[1800, 3000]` to 0 **before** validating the day, so a rejected year is
// validated against `days_in_month(0, month)` — and year 0 is a leap year, so
// `(29, 2, 1500)` is accepted as `29.2.0` while `(31, 2, 1500)` is rejected.

#include "td/telegram/Birthdate.h"
#include "td/telegram/td_api.h"
#include "td/telegram/telegram_api.h"

#include "td/utils/Slice.h"
#include "td/utils/StringBuilder.h"
#include "td/utils/misc.h"

#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <string>
#include <vector>

using td::Slice;

namespace {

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

td::int32 parse_i32(Slice token) {
  return td::to_integer<td::int32>(token);
}

std::string render(const td::Birthdate &birthdate) {
  td::StringBuilder sb;
  sb << birthdate;
  return sb.as_cslice().str();
}

std::string hex_of(const std::string &text) {
  static const char digits[] = "0123456789abcdef";
  if (text.empty()) {
    return "-";
  }
  std::string hex;
  hex.reserve(text.size() * 2);
  for (char raw : text) {
    auto value = static_cast<unsigned char>(raw);
    hex.push_back(digits[value >> 4]);
    hex.push_back(digits[value & 15]);
  }
  return hex;
}

std::string object_text(const td::Birthdate &birthdate) {
  auto object = birthdate.get_birthdate_object();
  if (object == nullptr) {
    return "null";
  }
  return std::to_string(object->day_) + "." + std::to_string(object->month_) + "." + std::to_string(object->year_);
}

std::string input_text(const td::Birthdate &birthdate) {
  auto object = birthdate.get_input_birthday();
  return "in=flags:" + std::to_string(object->flags_) + ":" + std::to_string(object->day_) + "." +
         std::to_string(object->month_) + "." + std::to_string(object->year_);
}

void print_birthdate(const char *src, const td::Birthdate &birthdate) {
  std::printf("bd src=%s empty=%d obj=%s %s print=%s\n", src, static_cast<int>(birthdate.is_empty()),
              object_text(birthdate).c_str(), input_text(birthdate).c_str(), hex_of(render(birthdate)).c_str());
}

td::Birthdate from_td(const std::vector<Slice> &tokens, size_t offset) {
  auto object = td::td_api::make_object<td::td_api::birthdate>();
  object->day_ = parse_i32(tokens[offset]);
  object->month_ = parse_i32(tokens[offset + 1]);
  object->year_ = parse_i32(tokens[offset + 2]);
  return td::Birthdate(object);
}

td::Birthdate from_api(const std::vector<Slice> &tokens, size_t offset) {
  auto object = td::telegram_api::make_object<td::telegram_api::birthday>();
  object->flags_ = parse_i32(tokens[offset]);
  object->day_ = parse_i32(tokens[offset + 1]);
  object->month_ = parse_i32(tokens[offset + 2]);
  object->year_ = parse_i32(tokens[offset + 3]);
  return td::Birthdate(std::move(object));
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: birthdate_probe <script.txt>\n");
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
    if (command == "td") {
      print_birthdate("td", from_td(tokens, 1));
    } else if (command == "api") {
      print_birthdate("api", from_api(tokens, 1));
    } else if (command == "empty") {
      td::Birthdate birthdate;
      print_birthdate("empty", birthdate);
    } else if (command == "nulltd") {
      auto null_object = td::td_api::object_ptr<td::td_api::birthdate>();
      td::Birthdate birthdate(null_object);
      print_birthdate("nulltd", birthdate);
    } else if (command == "nullapi") {
      auto null_object = td::telegram_api::object_ptr<td::telegram_api::birthday>();
      td::Birthdate birthdate(std::move(null_object));
      print_birthdate("nullapi", birthdate);
    } else if (command == "eqtd") {
      auto left = from_td(tokens, 1);
      auto right = from_td(tokens, 4);
      std::printf("eqtd eq=%d ne=%d\n", static_cast<int>(left == right), static_cast<int>(left != right));
    } else if (command == "eqta") {
      auto left = from_td(tokens, 2);
      auto right = from_api(tokens, 5);
      std::printf("eqta eq=%d ne=%d\n", static_cast<int>(left == right), static_cast<int>(left != right));
    } else {
      std::fprintf(stderr, "unknown command %s\n", command.str().c_str());
      return 2;
    }
  }
  return 0;
}