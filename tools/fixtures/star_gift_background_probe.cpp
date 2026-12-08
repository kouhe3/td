// Oracle for `td/telegram/StarGiftBackground.{h,cpp}`, driven by a script.
// No Td, no actor, no clock -- the whole file is one constructor over
// `telegram_api::object_ptr<telegram_api::starGiftBackground>` with no
// validation at all, the td_api object builder, `operator==` and `operator<<`:
//
//   1. the constructor copies `center_color_` / `edge_color_` / `text_color_`
//      verbatim into three `int32` fields -- no clamping, no range check, so
//      `-1`, `INT32_MIN`/`INT32_MAX` and values above `0xFFFFFF` survive;
//   2. `get_gift_background_object()` builds `td_api::giftBackground` from the
//      same three values in the same order;
//   3. `operator==` compares the three fields (and `operator!=` negates it);
//   4. `operator<<` prints `GiftBackground[<center>/<edge>/<text>]` in decimal.
//
// Commands:
//   sgb <c> <e> <t>            build telegram_api::starGiftBackground(c, e, t),
//                              construct td::StarGiftBackground from it, and
//                              print the three fields, the operator<< text and
//                              the td_api object (class id + its three fields)
//   cmp <c1> <e1> <t1> <c2> <e2> <t2>
//                              two backgrounds through `operator==`/
//                              `operator!=`
//
// Output (one line per command, stdout only):
//   sgb c=<d> e=<d> t=<d> print=<text> obj=<id> oc=<d> oe=<d> ot=<d>
//   cmp eq=<0|1> ne=<0|1>
//
// Notes measured against `td/generate/auto/td/telegram/td_api.h`:
//   * `td_api::giftBackground::ID` is 269232091;
//   * `telegram_api::starGiftBackground` is the only input class;
//   * `StarGiftBackground()` default-constructs the three colors to 0, but the
//     script grammar has no command for it (see the instrument's `unmeasured`).
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/star_gift_background_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/star_gift_background_probe.exe

#include "td/telegram/StarGiftBackground.h"
#include "td/telegram/td_api.h"

#include "td/utils/Slice.h"
#include "td/utils/StringBuilder.h"
#include "td/utils/misc.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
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

// strtoll, not to_integer: the corpus contains INT32_MIN, whose magnitude does
// not fit in a positive 32-bit accumulator.
long long parse_i64(Slice token) {
  std::string text = token.str();
  errno = 0;
  char *end = nullptr;
  long long value = std::strtoll(text.c_str(), &end, 10);
  if (end == text.c_str() || *end != '\0') {
    std::fprintf(stderr, "bad integer token\n");
    std::exit(2);
  }
  return value;
}

td::int32 parse_i32(Slice token) {
  return static_cast<td::int32>(parse_i64(token));
}

// `StarGiftBackground(const object_ptr<telegram_api::starGiftBackground> &)`:
// a straight, unvalidated copy of the three colors.
td::StarGiftBackground make_background(td::int32 center_color, td::int32 edge_color, td::int32 text_color) {
  auto object = td::telegram_api::make_object<td::telegram_api::starGiftBackground>(center_color, edge_color, text_color);
  return td::StarGiftBackground(object);
}

std::string render(const td::StarGiftBackground &background) {
  td::StringBuilder sb;
  sb << background;
  return sb.as_cslice().str();
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: star_gift_background_probe <script.txt>\n");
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
    if (command == "sgb") {
      td::int32 center_color = parse_i32(tokens[1]);
      td::int32 edge_color = parse_i32(tokens[2]);
      td::int32 text_color = parse_i32(tokens[3]);
      auto background = make_background(center_color, edge_color, text_color);
      auto gift_background = background.get_gift_background_object();
      // `get_id()` is private in the generated leaf class but public in the
      // `TlObject` base, so the call goes through the base pointer and still
      // dispatches on the vtable of the object that was really built.
      const td::td_api::Object *object = gift_background.get();
      std::printf("sgb c=%d e=%d t=%d print=%s obj=%d oc=%d oe=%d ot=%d\n", static_cast<int>(center_color),
                  static_cast<int>(edge_color), static_cast<int>(text_color), render(background).c_str(),
                  static_cast<int>(object->get_id()), static_cast<int>(gift_background->center_color_),
                  static_cast<int>(gift_background->edge_color_), static_cast<int>(gift_background->text_color_));
    } else if (command == "cmp") {
      auto lhs = make_background(parse_i32(tokens[1]), parse_i32(tokens[2]), parse_i32(tokens[3]));
      auto rhs = make_background(parse_i32(tokens[4]), parse_i32(tokens[5]), parse_i32(tokens[6]));
      std::printf("cmp eq=%d ne=%d\n", static_cast<int>(lhs == rhs), static_cast<int>(lhs != rhs));
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  std::fflush(stdout);
  return 0;
}