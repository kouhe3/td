// Oracle for `td/telegram/PeerColor.{h,cpp}`, driven by a script.
// No Td, no actor, no clock -- the whole file is one constructor over
// `telegram_api::object_ptr<telegram_api::PeerColor>` with five paths:
//
//   1. nullptr                       -> both ids keep their defaults
//   2. get_id() != peerColor::ID     -> LOG(ERROR), both ids keep defaults
//      (`peerColorCollectible` is the second subclass)
//   3. COLOR_MASK clear in flags_    -> color_ is ignored entirely
//   4. COLOR_MASK set                -> accent_color_id_ = AccentColorId(color_),
//      and an invalid one (`!is_valid()`, i.e. color_ < 0 -- there is NO upper
//      bound) is logged and reset to the default
//   5. background_emoji_id_ != 0     -> CustomEmojiId(background_emoji_id_),
//      and an invalid one (`is_valid()` is `id != 0`) is logged and reset; the
//      guard makes that reset arm unreachable, but it is mirrored literally.
//
// Commands:
//   pc <flags> <color> <emoji>   build telegram_api::peerColor(flags_, color_,
//                                background_emoji_id_) and construct
//                                td::PeerColor from it
//   pcnull                       the nullptr path
//   pccollectible                a peerColorCollectible through the same ctor
//
// Output (one line per command, stdout only; the LOG(ERROR) text goes to
// stderr and is not part of the criteria):
//   pc flags=<d> color=<d> emoji=<d> accent=<int32> accentvalid=<0|1>
//      emojiout=<int64> emojioutvalid=<0|1>
//   pcnull accent=<int32> accentvalid=<0|1> emojiout=<int64> emojioutvalid=<0|1>
//   pccollectible accent=<int32> accentvalid=<0|1> emojiout=<int64> emojioutvalid=<0|1>
//
// Notes measured against `td/generate/auto/td/telegram/telegram_api.h`:
//   * `telegram_api::peerColor::COLOR_MASK` is 1 (background_emoji_id_ is
//     gated by BACKGROUND_EMOJI_ID_MASK = 2, but the ctor tests the id value
//     itself, never that bit);
//   * `peerColor::ID` is -1253352753 and `peerColorCollectible::ID` is
//     -1178573926;
//   * the accumulator defaults are `AccentColorId()` (id -1) and
//     `CustomEmojiId()` (id 0).
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/peer_color_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/peer_color_probe.exe

#include "td/telegram/PeerColor.h"

#include "td/utils/Slice.h"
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

// strtoll, not to_integer: the corpus contains INT32_MAX and INT64_MIN, and the
// magnitude of INT64_MIN does not fit in a positive 64-bit accumulator.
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

void print_ids(const td::PeerColor &peer_color) {
  std::printf("accent=%d accentvalid=%d emojiout=%lld emojioutvalid=%d",
              static_cast<int>(peer_color.accent_color_id_.get()),
              static_cast<int>(peer_color.accent_color_id_.is_valid()),
              static_cast<long long>(peer_color.background_custom_emoji_id_.get()),
              static_cast<int>(peer_color.background_custom_emoji_id_.is_valid()));
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: peer_color_probe <script.txt>\n");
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
    if (command == "pc") {
      td::int32 flags = parse_i32(tokens[1]);
      td::int32 color = parse_i32(tokens[2]);
      td::int64 emoji = parse_i64(tokens[3]);
      auto colored = td::telegram_api::make_object<td::telegram_api::peerColor>(flags, color, emoji);
      td::telegram_api::object_ptr<td::telegram_api::PeerColor> object(colored.release());
      td::PeerColor peer_color(object);
      std::printf("pc flags=%d color=%d emoji=%lld ", static_cast<int>(flags), static_cast<int>(color),
                  static_cast<long long>(emoji));
      print_ids(peer_color);
      std::printf("\n");
    } else if (command == "pcnull") {
      td::telegram_api::object_ptr<td::telegram_api::PeerColor> object;
      td::PeerColor peer_color(object);
      std::printf("pcnull ");
      print_ids(peer_color);
      std::printf("\n");
    } else if (command == "pccollectible") {
      // The second subclass of telegram_api::PeerColor: get_id() is
      // peerColorCollectible::ID, so the ctor logs and returns the defaults
      // without touching any field of the collectible.
      auto collectible = td::telegram_api::make_object<td::telegram_api::peerColorCollectible>();
      td::telegram_api::object_ptr<td::telegram_api::PeerColor> object(collectible.release());
      td::PeerColor peer_color(object);
      std::printf("pccollectible ");
      print_ids(peer_color);
      std::printf("\n");
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  std::fflush(stdout);
  return 0;
}