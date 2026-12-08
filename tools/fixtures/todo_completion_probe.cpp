// Oracle for `td/telegram/ToDoCompletion.{h,cpp}` (the 32-line .cpp), driven by
// a script. No Td, no actor, no clock, no network: every row builds a real
// `telegram_api::todoCompletion` around the `Peer` subclass the script asks for
// and pushes it through the constructor, which is the whole face:
//
//   ToDoCompletion(telegram_api::object_ptr<telegram_api::todoCompletion> &&):
//     CHECK(completion != nullptr);
//     id_ = completion->id_;
//     completed_by_dialog_id_ = DialogId(completion->completed_by_);
//     date_ = completion->date_;
//
//   is_valid()  = completed_by_dialog_id_.is_valid() && date_ > 0
//   operator==  = all three fields equal; operator!= is its negation
//   add_dependencies(d) = d.add_message_sender_dependencies(completed_by_dialog_id_)
//
// `Dependencies::add_message_sender_dependencies` (Dependencies.cpp:92-98)
// splits on the dialog type: a User dialog inserts a `UserId` into the PRIVATE
// `user_ids` set, everything else goes through `add_dialog_and_dependencies`,
// which inserts the dialog id into `dialog_ids` -- the one set with a public
// getter, `get_dialog_ids()`.
//
// Commands (stdin-shaped script file, one command per line; blank lines and
// lines starting with `#` are skipped):
//   tdc <id> <peer kind: user|chat|channel> <peer id> <date>
//       build telegram_api::todoCompletion(id, <Peer subclass>(peer id), date),
//       construct ToDoCompletion from it, then narrate
//       -> `tdc id=<v> dialog=<v> valid=<0|1> date=<v>`
//   cmp <id A> <kind A> <peer id A> <date A> <id B> <kind B> <peer id B> <date B>
//       two values as above, then `operator==` / `operator!=`
//       -> `cmp eq=<0|1> ne=<0|1>`
//   deps <peer kind> <peer id>
//       construct a ToDoCompletion (id 0, date 1 -- neither is read by
//       add_dependencies), call add_dependencies on a fresh real `Dependencies`,
//       then print `get_dialog_ids()` SORTED, so FlatHashSet iteration order
//       never leaks
//       -> `deps n=<v> ids=<ascending comma list or ->`
//
// `dialog=` prints `DialogId::get()`, i.e. the user id for `peerUser`,
// `-chat_id` for `peerChat`, `ZERO_CHANNEL_ID - channel_id`
// (= -1000000000000 - id) for `peerChannel`.
//
//   todo_completion_probe --check null   the constructor's
//                                        `CHECK(completion != nullptr)`, one per
//                                        process: a null object_ptr aborts.
//
// Measured behaviour this probe encodes:
//   * the constructor copies the three values verbatim (no clamping, no
//     validity filtering of `id_` or `date_`);
//   * `is_valid()` needs BOTH halves: a valid dialog and `date_ > 0` -- `date`
//     0 and -1 are invalid, 1 is valid;
//   * `==` compares id, dialog id and date; `!=` is exactly its negation;
//   * `deps` on a User row leaves `dialog_ids` empty (`n=0 ids=-`): the UserId
//     went into the private `user_ids` set, which has no getter -- the
//     instrument records that half as `unmeasured`;
//   * `deps` on chat/channel rows adds exactly that dialog id (-chat_id and
//     -1000000000000 - channel_id);
//   * a null object_ptr trips `CHECK(completion != nullptr)` in the ctor.
//
// Build from the repo root against a configured C:/projects/td/.td-build. The lane needs
// `Dependencies.cpp`, whose `resolve_force` pulls in Td/UserManager/ChatManager
// (and through them the binlog), so tddb/libtddb.a and sqlite/libtdsqlite.a are
// in the group as well:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/todo_completion_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/todo_completion_probe.exe

#include "td/telegram/ToDoCompletion.h"

#include "td/telegram/Dependencies.h"
#include "td/telegram/telegram_api.h"

#include "td/utils/Slice.h"
#include "td/utils/misc.h"

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <string>
#include <utility>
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

// strtoll, not to_integer: the script may carry ids outside the positive int32
// range and the dialog id of a channel is ~-1e12.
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

td::telegram_api::object_ptr<td::telegram_api::Peer> make_peer(Slice kind, td::int64 peer_id) {
  if (kind == "user") {
    return td::telegram_api::make_object<td::telegram_api::peerUser>(peer_id);
  }
  if (kind == "chat") {
    return td::telegram_api::make_object<td::telegram_api::peerChat>(peer_id);
  }
  if (kind == "channel") {
    return td::telegram_api::make_object<td::telegram_api::peerChannel>(peer_id);
  }
  std::fprintf(stderr, "bad peer kind\n");
  std::exit(2);
}

// One real telegram_api object -> the face under test.
td::ToDoCompletion build_completion(Slice kind, td::int64 peer_id, td::int32 id, td::int32 date) {
  auto completion = td::telegram_api::make_object<td::telegram_api::todoCompletion>(id, make_peer(kind, peer_id), date);
  return td::ToDoCompletion(std::move(completion));
}

void print_tdc(const td::ToDoCompletion &completion) {
  std::printf("tdc id=%d dialog=%lld valid=%d date=%d\n", static_cast<int>(completion.id_),
              static_cast<long long>(completion.completed_by_dialog_id_.get()),
              completion.is_valid() ? 1 : 0, static_cast<int>(completion.date_));
}

void print_deps(Slice kind, td::int64 peer_id) {
  // id/date are unread by add_dependencies; only the dialog matters.
  auto completion = build_completion(kind, peer_id, 0, 1);
  td::Dependencies dependencies;
  completion.add_dependencies(dependencies);

  std::vector<td::int64> ids;
  for (auto dialog_id : dependencies.get_dialog_ids()) {
    ids.push_back(dialog_id.get());
  }
  std::sort(ids.begin(), ids.end());

  std::printf("deps n=%zu ids=", ids.size());
  for (size_t i = 0; i < ids.size(); i++) {
    std::printf("%s%lld", i == 0 ? "" : ",", static_cast<long long>(ids[i]));
  }
  if (ids.empty()) {
    std::printf("-");
  }
  std::printf("\n");
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc == 3 && std::strcmp(argv[1], "--check") == 0) {
    Slice check_case(argv[2]);
    std::printf("before\n");
    std::fflush(stdout);
    if (check_case == "null") {
      // `CHECK(completion != nullptr)` in the constructor.
      td::telegram_api::object_ptr<td::telegram_api::todoCompletion> null_completion;
      td::ToDoCompletion completion(std::move(null_completion));
      std::printf("after id=%d date=%d\n", static_cast<int>(completion.id_), static_cast<int>(completion.date_));
    } else {
      std::fprintf(stderr, "unknown check case\n");
      return 2;
    }
    std::fflush(stdout);
    return 0;
  }
  if (argc != 2) {
    std::fprintf(stderr, "usage: todo_completion_probe <script.txt>\n");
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
    if (command == "tdc") {
      if (tokens.size() != 5) {
        std::fprintf(stderr, "bad tdc command\n");
        return 2;
      }
      auto completion = build_completion(tokens[2], parse_i64(tokens[3]), parse_i32(tokens[1]), parse_i32(tokens[4]));
      print_tdc(completion);
    } else if (command == "cmp") {
      if (tokens.size() != 9) {
        std::fprintf(stderr, "bad cmp command\n");
        return 2;
      }
      auto first = build_completion(tokens[2], parse_i64(tokens[3]), parse_i32(tokens[1]), parse_i32(tokens[4]));
      auto second = build_completion(tokens[6], parse_i64(tokens[7]), parse_i32(tokens[5]), parse_i32(tokens[8]));
      std::printf("cmp eq=%d ne=%d\n", first == second ? 1 : 0, first != second ? 1 : 0);
    } else if (command == "deps") {
      if (tokens.size() != 3) {
        std::fprintf(stderr, "bad deps command\n");
        return 2;
      }
      print_deps(tokens[1], parse_i64(tokens[2]));
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  std::fflush(stdout);
  return 0;
}