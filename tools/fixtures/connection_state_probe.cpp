// Oracle for `td/telegram/ConnectionState.{h,cpp}`, driven by a script.
// No Td, no actor, no clock -- the whole file is one six-arm switch behind
// `get_update_connection_state_object(ConnectionState)`, over
// `enum class ConnectionState : int32 { WaitingForNetwork, ConnectingToProxy,
//  Connecting, Updating, Ready, Empty }` (Empty = 5 is UNREACHABLE,
// everything else is LOG(FATAL)).
//
//   connection_state_probe <script.txt>
//   connection_state_probe --check <case>   one fixed case per process:
//     st_empty       get_update_connection_state_object(static_cast<ConnectionState>(5))
//                    -> Empty arm -> UNREACHABLE
//     st_oor         get_update_connection_state_object(static_cast<ConnectionState>(6))
//                    -> default arm -> LOG(FATAL) << "State = 6"
//
// Commands:
//   st <0..4>     the wrapper over a legal state:
//                 update = update->get_id() (the updateConnectionState class id),
//                 state  = update->state->get_id() (the inner class id)
//   name <0..5>   the enum name table below, printable up to Empty
//
// Measured behaviour this probe encodes:
//   * each of the five legal states maps to one td_api ConnectionState class:
//     WaitingForNetwork -> connectionStateWaitingForNetwork, and so on, in the
//     enum's own order; the wrapper is an identity pass-through, so `state` is
//     exactly the class id the file-static get_connection_state_object returns;
//   * Empty never reaches td_api: it is the UNREACHABLE arm;
//   * a value past Empty falls to `default:` and LOG(FATAL);
//   * the probe's name table is pinned to the enum by the static_asserts, so a
//     reordered enum breaks the build instead of silently lying.
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/connection_state_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/connection_state_probe.exe

#include "td/telegram/ConnectionState.h"
#include "td/telegram/td_api.h"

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

using State = td::ConnectionState;

// The enum order is the contract; these pin the name table below to it.
static_assert(static_cast<int>(State::WaitingForNetwork) == 0, "enum order");
static_assert(static_cast<int>(State::ConnectingToProxy) == 1, "enum order");
static_assert(static_cast<int>(State::Connecting) == 2, "enum order");
static_assert(static_cast<int>(State::Updating) == 3, "enum order");
static_assert(static_cast<int>(State::Ready) == 4, "enum order");
static_assert(static_cast<int>(State::Empty) == 5, "enum order");

const char *const STATE_NAMES[] = {"WaitingForNetwork", "ConnectingToProxy", "Connecting",
                                   "Updating",           "Ready",              "Empty"};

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

int parse_index(Slice token) {
  return static_cast<int>(td::to_integer<td::int32>(token));
}

// The generated classes keep their `get_id()` override private; the public
// declaration lives in `TlObject`, so read the id through that base type. The
// virtual call still lands on the concrete class's override.
td::int32 object_id(const td::TlObject *object) {
  return object->get_id();
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc == 3 && std::strcmp(argv[1], "--check") == 0) {
    Slice check_case(argv[2]);
    std::printf("before\n");
    std::fflush(stdout);
    if (check_case == "st_empty") {
      auto update = td::get_update_connection_state_object(static_cast<State>(5));
      std::printf("after=%d\n", object_id(update->state_.get()));
    } else if (check_case == "st_oor") {
      auto update = td::get_update_connection_state_object(static_cast<State>(6));
      std::printf("after=%d\n", object_id(update->state_.get()));
    } else {
      std::fprintf(stderr, "unknown check case\n");
      return 2;
    }
    std::fflush(stdout);
    return 0;
  }
  if (argc != 2) {
    std::fprintf(stderr, "usage: connection_state_probe <script.txt>\n");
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
    if (command == "st") {
      int n = parse_index(tokens[1]);
      if (n < 0 || n > 4) {
        std::fprintf(stderr, "st out of narration range\n");
        return 2;
      }
      auto update = td::get_update_connection_state_object(static_cast<State>(n));
      std::printf("st n=%d update=%d state=%d\n", n, object_id(update.get()), object_id(update->state_.get()));
    } else if (command == "name") {
      int n = parse_index(tokens[1]);
      if (n < 0 || n > 5) {
        std::fprintf(stderr, "name out of range\n");
        return 2;
      }
      std::printf("name n=%d text=%s\n", n, STATE_NAMES[n]);
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  std::fflush(stdout);
  return 0;
}