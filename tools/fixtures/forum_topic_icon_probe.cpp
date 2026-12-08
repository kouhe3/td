// Oracle for `td/telegram/ForumTopicIcon.{h,cpp}`, driven by a script:
//
//   forum_topic_icon_probe <script.txt>
//
// Commands: `icon <color> <emoji>` / `edit <color> <emoji> <new_emoji> <times>` /
// `eq <c1> <e1> <c2> <e2>` / `obj <color> <emoji>`.
//
// Build:
//
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/forum_topic_icon_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/tdutils/libtdutils.a
//   C:/projects/td/.td-build/tdactor/libtdactor.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/forum_topic_icon_probe.exe
//
// Facts this probe encodes (docs/facts.md F399): the color is masked with
// `0xFFFFFF` in the constructor, `edit_custom_emoji_id` returns whether the id
// actually changed (and the second call with the same id returns 0), and the
// print appends the emoji only when it is valid.

#include "td/telegram/CustomEmojiId.h"
#include "td/telegram/ForumTopicIcon.h"
#include "td/telegram/td_api.h"

#include "td/utils/Slice.h"
#include "td/utils/StringBuilder.h"
#include "td/utils/misc.h"

#include <cstdio>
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

td::int32 parse_i32(Slice token) {
  return td::to_integer<td::int32>(token);
}

td::int64 parse_i64(Slice token) {
  return td::to_integer<td::int64>(token);
}

std::string render(const td::ForumTopicIcon &icon) {
  td::StringBuilder sb;
  sb << icon;
  return sb.as_cslice().str();
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: forum_topic_icon_probe <script.txt>\n");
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
    if (command == "icon") {
      td::ForumTopicIcon icon(parse_i32(tokens[1]), parse_i64(tokens[2]));
      auto object = icon.get_forum_topic_icon_object();
      std::printf("icon color=%d emoji=%lld print=%s\n", object->color_,
                  static_cast<long long>(object->custom_emoji_id_), render(icon).c_str());
    } else if (command == "edit") {
      td::ForumTopicIcon icon(parse_i32(tokens[1]), parse_i64(tokens[2]));
      auto new_emoji = td::CustomEmojiId(parse_i64(tokens[3]));
      auto times = parse_i32(tokens[4]);
      auto object = icon.get_forum_topic_icon_object();
      std::printf("edit color=%d", object->color_);
      for (int i = 0; i < times; i++) {
        std::printf(" step%d=%d", i, static_cast<int>(icon.edit_custom_emoji_id(new_emoji)));
      }
      object = icon.get_forum_topic_icon_object();
      std::printf(" final=%lld print=%s\n", static_cast<long long>(object->custom_emoji_id_),
                  render(icon).c_str());
    } else if (command == "eq") {
      td::ForumTopicIcon left(parse_i32(tokens[1]), parse_i64(tokens[2]));
      td::ForumTopicIcon right(parse_i32(tokens[3]), parse_i64(tokens[4]));
      std::printf("eq=%d ne=%d\n", static_cast<int>(left == right), static_cast<int>(left != right));
    } else if (command == "obj") {
      td::ForumTopicIcon icon(parse_i32(tokens[1]), parse_i64(tokens[2]));
      auto object = icon.get_forum_topic_icon_object();
      std::printf("obj id=%d color=%d emoji=%lld\n", td::td_api::forumTopicIcon::ID, object->color_,
                  static_cast<long long>(object->custom_emoji_id_));
    } else {
      std::fprintf(stderr, "unknown command %s\n", command.str().c_str());
      return 2;
    }
  }
  return 0;
}