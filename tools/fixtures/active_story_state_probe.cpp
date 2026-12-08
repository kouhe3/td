// Oracle for `td/telegram/ActiveStoryState.{h,cpp}`, driven by a script:
//
//   active_story_state_probe <script.txt>
//
// Commands: `state <max_active> <max_read> <live>` and
// `eq <a1> <r1> <l1> <a2> <r2> <l2>`.
//
// Build:
//
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/active_story_state_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/tdutils/libtdutils.a
//   C:/projects/td/.td-build/tdactor/libtdactor.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/active_story_state_probe.exe
//
// Facts this probe encodes (docs/facts.md F402): the object is null unless the
// max active id is a server id, a live story wins over unread/read, and `==`
// compares the ids only in the live case — otherwise it compares just
// "has unread", so two different read ids on the same side of the active id are
// equal. `has_unread_stories()` has a caller-side CHECK for the live state, but
// the public API never calls it there, so the probe has no `--check` mode.

#include "td/telegram/ActiveStoryState.h"
#include "td/telegram/StoryId.h"
#include "td/telegram/td_api.h"

#include "td/utils/Slice.h"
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

td::ActiveStoryState make_state(Slice active, Slice read, Slice live) {
  return td::ActiveStoryState(td::StoryId(parse_i32(active)), td::StoryId(parse_i32(read)), parse_i32(live) != 0);
}

const char *describe(const td::td_api::object_ptr<td::td_api::ActiveStoryState> &object, long long *id) {
  *id = 0;
  if (object == nullptr) {
    return "none";
  }
  switch (object->get_id()) {
    case td::td_api::activeStoryStateLive::ID:
      *id = static_cast<const td::td_api::activeStoryStateLive *>(object.get())->story_id_;
      return "live";
    case td::td_api::activeStoryStateUnread::ID:
      return "unread";
    case td::td_api::activeStoryStateRead::ID:
      return "read";
    default:
      return "other";
  }
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: active_story_state_probe <script.txt>\n");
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
    if (command == "state") {
      auto state = make_state(tokens[1], tokens[2], tokens[3]);
      long long story_id = 0;
      auto name = describe(state.get_active_story_state_object(), &story_id);
      std::printf("state a=%d r=%d live=%d obj=%s objid=%lld\n", parse_i32(tokens[1]), parse_i32(tokens[2]),
                  parse_i32(tokens[3]), name, story_id);
    } else if (command == "eq") {
      auto left = make_state(tokens[1], tokens[2], tokens[3]);
      auto right = make_state(tokens[4], tokens[5], tokens[6]);
      std::printf("eq=%d ne=%d\n", static_cast<int>(left == right), static_cast<int>(left != right));
    } else {
      std::fprintf(stderr, "unknown command %s\n", command.str().c_str());
      return 2;
    }
  }
  return 0;
}