// Oracle for `td/telegram/InputDialogId.{h,cpp}`, driven by a script.
// No `Td`, no actor, no clock: the whole .cpp is a pair (DialogId, access_hash)
// plus conversions to/from wire `telegram_api::InputPeer` objects.
//
// Measured behaviour this probe encodes (docs/facts.md):
//   1. `InputDialogId(const tl_object_ptr<InputPeer>&)`: a valid `inputPeerUser`
//      / `inputPeerChat` / `inputPeerChannel` stores the dialog id and (for
//      user/channel) the access hash, `inputPeerChat` leaves the hash 0; empty,
//      self, the FromMessage classes and invalid ids are LOG(ERROR)-ed and leave
//      the default invalid value; a null pointer is `CHECK`ed;
//   2. `get_input_peer()`: user/chat/channel objects, and `nullptr` for
//      `SecretChat` and `None`;
//   3. `get_input_dialog_ids(peers, added)`: invalid peers are skipped, the
//      first peer per dialog id wins (later duplicates are dropped, hash
//      included), a pre-filled `added` set can block one, order is input order;
//   4. `get_dialog_ids`: plain projection;
//   5. `get_input_peers`: same as `get_input_peer` per element with a `CHECK`
//      that each one is non-null;
//   6. `get_input_dialog_peers`: same, wrapping each non-null peer in
//      `telegram_api::inputDialogPeer` and silently skipping nulls;
//   7. `are_equivalent`: secret chats are skipped on BOTH sides at each step,
//      then the remaining dialog ids must match pairwise, and both sides must
//      run out together (so trailing secret chats are ignored);
//   8. `contains`: any member with the dialog id;
//   9. `remove`: `td::remove_if` -- removes EVERY matching entry, keeps the
//      order of the rest, returns whether anything was removed.
//
// Commands (blank lines and '#' comments skipped):
//   mk <spec>                    construct and print one input dialog id
//   peer <spec>                  get_input_peer() of one
//   list <csv|none> [<csv|none>] get_input_dialog_ids; the optional second CSV
//                                pre-fills the `added_dialog_ids` set
//   peers <csv>                  get_input_peers (each must be non-null)
//   dpeers <csv>                 get_input_dialog_peers
//   equiv <csv> ;; <csv>         are_equivalent
//   contains <csv> <spec>        contains
//   remove <csv> <spec>          remove + the remaining vector
//
// A spec is one of:
//   u<id>:<hash>   inputPeerUser / DialogId(UserId)
//   c<id>          inputPeerChat / DialogId(ChatId)
//   h<id>:<hash>   inputPeerChannel / DialogId(ChannelId)
//   s<id>          secret-chat DialogId (no wire peer exists for it here)
//   e              inputPeerEmpty   (a wire peer only)
//   f              inputPeerSelf    (a wire peer only)
//   -              default InputDialogId / default DialogId
// A CSV is comma-separated specs; `none` is the empty vector.
//
// Output:
//   mk t=<type> valid=<0|1> raw=<d> print=<text> peer=<peer>
//   peer peer=<peer>
//   list n=<d>            then one ` item ...` per element (same shape as `mk`)
//   peers n=<d>           then ` item peer=<peer>`
//   dpeers n=<d>          then ` item id=<d> peer=<peer>`
//   equiv eq=<0|1>
//   contains e=<0|1>
//   remove removed=<0|1> n=<d>   then ` item ...` per remaining element
// A peer is `null`, or `id=<class> u=<user> h=<hash>` / `id=<class> c=<chat>` /
// `id=<class> h=<channel> a=<hash>` / `id=<class>` for empty/self.
//
// Build from the repo root against a configured C:/projects/td/.td-build (InputDialogId
// pulls in the Binlog side of libtdcore, hence tddb/sqlite in the group):
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/input_dialog_id_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/input_dialog_id_probe.exe

#include "td/telegram/InputDialogId.h"

#include "td/telegram/ChannelId.h"
#include "td/telegram/ChatId.h"
#include "td/telegram/DialogId.h"
#include "td/telegram/SecretChatId.h"
#include "td/telegram/UserId.h"
#include "td/telegram/telegram_api.h"

#include "td/utils/FlatHashSet.h"
#include "td/utils/Slice.h"
#include "td/utils/StringBuilder.h"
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

td::int64 parse_i64(Slice token) {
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

struct Spec {
  char kind = '-';
  td::int64 id = 0;
  td::int64 hash = 0;
};

// `u<id>:<hash>` / `c<id>` / `h<id>:<hash>` / `s<id>` / `e` / `f` / `-`.
Spec parse_spec(Slice token) {
  Spec spec;
  if (token.empty()) {
    std::fprintf(stderr, "empty spec\n");
    std::exit(2);
  }
  spec.kind = static_cast<char>(token[0]);
  auto rest = token.substr(1);
  if (spec.kind == 'u' || spec.kind == 'h') {
    auto colon = rest.find(':');
    if (colon == Slice::npos) {
      std::fprintf(stderr, "missing access hash\n");
      std::exit(2);
    }
    spec.id = parse_i64(rest.substr(0, colon));
    spec.hash = parse_i64(rest.substr(colon + 1));
  } else if (spec.kind == 'c' || spec.kind == 's') {
    spec.id = parse_i64(rest);
  } else if (spec.kind != 'e' && spec.kind != 'f' && spec.kind != '-') {
    std::fprintf(stderr, "bad spec kind\n");
    std::exit(2);
  }
  return spec;
}

vector<Spec> parse_spec_csv(Slice token) {
  vector<Spec> specs;
  if (token == "none") {
    return specs;
  }
  for (auto part : td::full_split(token, ',')) {
    specs.push_back(parse_spec(part));
  }
  return specs;
}

td::tl_object_ptr<td::telegram_api::InputPeer> make_peer(const Spec &spec) {
  using namespace td;
  switch (spec.kind) {
    case 'u':
      return telegram_api::make_object<telegram_api::inputPeerUser>(spec.id, spec.hash);
    case 'c':
      return telegram_api::make_object<telegram_api::inputPeerChat>(spec.id);
    case 'h':
      return telegram_api::make_object<telegram_api::inputPeerChannel>(spec.id, spec.hash);
    case 'e':
      return telegram_api::make_object<telegram_api::inputPeerEmpty>();
    case 'f':
      return telegram_api::make_object<telegram_api::inputPeerSelf>();
    default:
      return nullptr;
  }
}

td::DialogId make_dialog(const Spec &spec) {
  switch (spec.kind) {
    case 'u':
      return td::DialogId(td::UserId(spec.id));
    case 'c':
      return td::DialogId(td::ChatId(spec.id));
    case 'h':
      return td::DialogId(td::ChannelId(spec.id));
    case 's':
      return td::DialogId(td::SecretChatId(static_cast<td::int32>(spec.id)));
    default:
      return td::DialogId();
  }
}

td::InputDialogId make_input_dialog_id(const Spec &spec) {
  if (spec.kind == '-') {
    return td::InputDialogId();
  }
  if (spec.kind == 's') {
    return td::InputDialogId(make_dialog(spec));
  }
  return td::InputDialogId(make_peer(spec));
}

const char *type_name(td::DialogType type) {
  switch (type) {
    case td::DialogType::None:
      return "None";
    case td::DialogType::User:
      return "User";
    case td::DialogType::Chat:
      return "Chat";
    case td::DialogType::Channel:
      return "Channel";
    case td::DialogType::SecretChat:
      return "SecretChat";
  }
  return "?";
}

string render_dialog(td::DialogId dialog_id) {
  td::StringBuilder sb;
  sb << dialog_id;
  return sb.as_cslice().str();
}

string render_peer(const td::tl_object_ptr<td::telegram_api::InputPeer> &peer) {
  if (peer == nullptr) {
    return "null";
  }
  const td::telegram_api::Object *base = peer.get();
  td::StringBuilder sb;
  using namespace td;
  switch (base->get_id()) {
    case telegram_api::inputPeerUser::ID: {
      auto input = static_cast<const telegram_api::inputPeerUser *>(peer.get());
      sb << "id=" << base->get_id() << " u=" << input->user_id_ << " h=" << input->access_hash_;
      break;
    }
    case telegram_api::inputPeerChat::ID: {
      auto input = static_cast<const telegram_api::inputPeerChat *>(peer.get());
      sb << "id=" << base->get_id() << " c=" << input->chat_id_;
      break;
    }
    case telegram_api::inputPeerChannel::ID: {
      auto input = static_cast<const telegram_api::inputPeerChannel *>(peer.get());
      sb << "id=" << base->get_id() << " h=" << input->channel_id_ << " a=" << input->access_hash_;
      break;
    }
    default:
      sb << "id=" << base->get_id();
      break;
  }
  return sb.as_cslice().str();
}

void print_input_dialog_id(const char *prefix, const td::InputDialogId &input_dialog_id) {
  auto dialog_id = input_dialog_id.get_dialog_id();
  std::printf("%s t=%s valid=%d raw=%lld print=%s peer=%s\n", prefix, type_name(dialog_id.get_type()),
              static_cast<int>(input_dialog_id.is_valid()), static_cast<long long>(dialog_id.get()),
              render_dialog(dialog_id).c_str(), render_peer(input_dialog_id.get_input_peer()).c_str());
}

void print_items(const vector<td::InputDialogId> &input_dialog_ids) {
  for (const auto &input_dialog_id : input_dialog_ids) {
    print_input_dialog_id(" item", input_dialog_id);
  }
}

void flush_stdout() {
  std::fflush(stdout);
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc == 3 && std::strcmp(argv[1], "--check") == 0) {
    Slice check_case(argv[2]);
    if (check_case == "null_peer") {
      std::printf("before=null\n");
      flush_stdout();
      td::InputDialogId input_dialog_id(static_cast<td::tl_object_ptr<td::telegram_api::InputPeer>>(nullptr));
      std::printf("after=%d\n", static_cast<int>(input_dialog_id.is_valid()));
      return 0;
    }
    if (check_case == "null_in_list") {
      vector<td::tl_object_ptr<td::telegram_api::InputPeer>> peers;
      peers.push_back(nullptr);
      std::printf("before=list\n");
      flush_stdout();
      auto result = td::InputDialogId::get_input_dialog_ids(peers);
      std::printf("after=%d\n", static_cast<int>(result.size()));
      return 0;
    }
    if (check_case == "secret_peers") {
      vector<td::InputDialogId> ids;
      ids.push_back(td::InputDialogId(td::DialogId(td::SecretChatId(5))));
      std::printf("before=secret\n");
      flush_stdout();
      auto peers = td::InputDialogId::get_input_peers(ids);
      std::printf("after=%d\n", static_cast<int>(peers.size()));
      return 0;
    }
    if (check_case == "invalid_peers") {
      vector<td::InputDialogId> ids;
      ids.push_back(td::InputDialogId());
      std::printf("before=invalid\n");
      flush_stdout();
      auto peers = td::InputDialogId::get_input_peers(ids);
      std::printf("after=%d\n", static_cast<int>(peers.size()));
      return 0;
    }
    std::fprintf(stderr, "unknown check case\n");
    return 2;
  }

  if (argc != 2) {
    std::fprintf(stderr, "usage: input_dialog_id_probe <script.txt>\n");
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
    if (command == "mk") {
      auto input_dialog_id = make_input_dialog_id(parse_spec(tokens[1]));
      print_input_dialog_id("mk", input_dialog_id);
    } else if (command == "peer") {
      auto input_dialog_id = make_input_dialog_id(parse_spec(tokens[1]));
      std::printf("peer peer=%s\n", render_peer(input_dialog_id.get_input_peer()).c_str());
    } else if (command == "list") {
      vector<td::tl_object_ptr<td::telegram_api::InputPeer>> peers;
      for (const auto &spec : parse_spec_csv(tokens[1])) {
        if (spec.kind != 'u' && spec.kind != 'c' && spec.kind != 'h' && spec.kind != 'e' &&
            spec.kind != 'f') {
          std::fprintf(stderr, "list only takes wire peers\n");
          return 2;
        }
        peers.push_back(make_peer(spec));
      }
      td::FlatHashSet<td::DialogId, td::DialogIdHash> added;
      if (tokens.size() > 2 && tokens[2] != "none") {
        for (const auto &spec : parse_spec_csv(tokens[2])) {
          added.insert(make_dialog(spec));
        }
      }
      auto result = td::InputDialogId::get_input_dialog_ids(peers, &added);
      std::printf("list n=%d\n", static_cast<int>(result.size()));
      print_items(result);
    } else if (command == "peers") {
      vector<td::InputDialogId> ids;
      for (const auto &spec : parse_spec_csv(tokens[1])) {
        ids.push_back(make_input_dialog_id(spec));
      }
      auto peers = td::InputDialogId::get_input_peers(ids);
      std::printf("peers n=%d\n", static_cast<int>(peers.size()));
      for (const auto &peer : peers) {
        std::printf(" item peer=%s\n", render_peer(peer).c_str());
      }
    } else if (command == "dpeers") {
      vector<td::InputDialogId> ids;
      for (const auto &spec : parse_spec_csv(tokens[1])) {
        ids.push_back(make_input_dialog_id(spec));
      }
      auto peers = td::InputDialogId::get_input_dialog_peers(ids);
      std::printf("dpeers n=%d\n", static_cast<int>(peers.size()));
      for (const auto &peer : peers) {
        const td::telegram_api::Object *base = peer.get();
        auto input = static_cast<const td::telegram_api::inputDialogPeer *>(peer.get());
        std::printf(" item id=%d peer=%s\n", static_cast<int>(base->get_id()),
                    render_peer(input->peer_).c_str());
      }
    } else if (command == "equiv") {
      size_t separator = tokens.size();
      for (size_t i = 1; i < tokens.size(); i++) {
        if (tokens[i] == ";;") {
          separator = i;
          break;
        }
      }
      if (separator == tokens.size()) {
        std::fprintf(stderr, "equiv needs a ;; separator\n");
        return 2;
      }
      vector<td::InputDialogId> lhs;
      for (size_t i = 1; i < separator; i++) {
        for (const auto &spec : parse_spec_csv(tokens[i])) {
          lhs.push_back(make_input_dialog_id(spec));
        }
      }
      vector<td::InputDialogId> rhs;
      for (size_t i = separator + 1; i < tokens.size(); i++) {
        for (const auto &spec : parse_spec_csv(tokens[i])) {
          rhs.push_back(make_input_dialog_id(spec));
        }
      }
      std::printf("equiv eq=%d\n", static_cast<int>(td::InputDialogId::are_equivalent(lhs, rhs)));
    } else if (command == "contains" || command == "remove") {
      vector<td::InputDialogId> ids;
      for (const auto &spec : parse_spec_csv(tokens[1])) {
        ids.push_back(make_input_dialog_id(spec));
      }
      auto dialog_id = make_dialog(parse_spec(tokens[2]));
      if (command == "contains") {
        std::printf("contains e=%d\n", static_cast<int>(td::InputDialogId::contains(ids, dialog_id)));
      } else {
        bool removed = td::InputDialogId::remove(ids, dialog_id);
        std::printf("remove removed=%d n=%d\n", static_cast<int>(removed), static_cast<int>(ids.size()));
        print_items(ids);
      }
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  std::fflush(stdout);
  return 0;
}