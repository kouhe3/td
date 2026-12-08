// Oracle for `td/telegram/InputGroupCallId.{h,cpp}`, driven by a script.
// No Td, no actor, no clock -- the whole face is a two-int64 struct
// (`group_call_id_`, `access_hash_`), two constructors and a handful of
// predicates.
//
//   input_group_call_id_probe <script.txt>
//   input_group_call_id_probe --check null   the `CHECK` arm of the object
//                                            constructor, one per process
//
// Commands:
//   mk <id> <hash>                         InputGroupCallId(id, hash); prints
//                                          is_valid(), operator<<, get_hash()
//                                          and get_group_call_id()
//   eq <id1> <hash1> <id2> <hash2>         operator== / operator!= /
//                                          is_identical over two values
//   tl <id> <hash>                         get_input_group_call() -> construct
//                                          a second value from that object,
//                                          then read its id and its access hash
//                                          back out of get_input_group_call()
//   tlslug                                 an inputGroupCallSlug behind
//                                          object_ptr<InputGroupCall>: the
//                                          `get_id() != inputGroupCall::ID` arm
//
// Measured behaviour this probe encodes:
//   * operator== compares ONLY group_call_id_, so two values with the same id
//     and different access hashes are equal but not identical;
//   * is_identical compares both fields;
//   * is_valid() is `group_call_id_ != 0` and ignores the access hash;
//   * get_hash() is `Hash<int64>()(group_call_id_)` -- not the access hash and
//     not the pair;
//   * operator<< renders `input group call <id>` with no access hash;
//   * the object constructor stores `id_`/`access_hash_` verbatim for a real
//     `inputGroupCall`, but a wrong-class object (inputGroupCallSlug) is only
//     LOG(ERROR)-ed and leaves BOTH fields at zero;
//   * a null object_ptr trips `CHECK(input_group_call != nullptr)`.
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/input_group_call_id_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/input_group_call_id_probe.exe

#include "td/telegram/InputGroupCallId.h"
#include "td/telegram/telegram_api.h"

#include "td/utils/Slice.h"
#include "td/utils/StringBuilder.h"
#include "td/utils/misc.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <string>
#include <utility>
#include <vector>

using td::Slice;

namespace {

// The two class ids the object constructor branches on; a regenerated schema
// breaks the build instead of silently moving the wrong-class arm.
static_assert(td::telegram_api::inputGroupCall::ID == -659913713, "inputGroupCall id");
static_assert(td::telegram_api::inputGroupCallSlug::ID == -33127873, "inputGroupCallSlug id");

using ApiInputGroupCall = td::telegram_api::object_ptr<td::telegram_api::InputGroupCall>;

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

td::int64 parse_i64(Slice token) {
  return td::to_integer<td::int64>(token);
}

td::int64 parse_i64(const std::vector<Slice> &tokens, size_t index) {
  if (index >= tokens.size()) {
    std::fprintf(stderr, "missing argument\n");
    std::exit(2);
  }
  return parse_i64(tokens[index]);
}

std::string render(td::InputGroupCallId value) {
  td::StringBuilder sb;
  sb << value;
  return sb.as_cslice().str();
}

// The access hash the value would put back on the wire. The header exposes no
// access-hash getter, so read it off the object the value builds.
td::int64 wire_access_hash(td::InputGroupCallId value) {
  return value.get_input_group_call()->access_hash_;
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc == 3 && std::strcmp(argv[1], "--check") == 0) {
    Slice check_case(argv[2]);
    std::printf("before\n");
    std::fflush(stdout);
    if (check_case == "null") {
      // `CHECK(input_group_call != nullptr)` in the object constructor.
      ApiInputGroupCall null_object;
      td::InputGroupCallId value(null_object);
      std::printf("after=%lld\n", static_cast<long long>(value.get_group_call_id()));
    } else {
      std::fprintf(stderr, "unknown check case\n");
      return 2;
    }
    std::fflush(stdout);
    return 0;
  }
  if (argc != 2) {
    std::fprintf(stderr, "usage: input_group_call_id_probe <script.txt>\n");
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
      auto id = parse_i64(tokens, 1);
      auto hash = parse_i64(tokens, 2);
      auto value = td::InputGroupCallId(id, hash);
      std::printf("mk id=%lld hash=%lld valid=%d print=%s hash=%u get=%lld\n", static_cast<long long>(id),
                  static_cast<long long>(hash), value.is_valid() ? 1 : 0, render(value).c_str(),
                  static_cast<unsigned>(value.get_hash()), static_cast<long long>(value.get_group_call_id()));
    } else if (command == "eq") {
      auto first = td::InputGroupCallId(parse_i64(tokens, 1), parse_i64(tokens, 2));
      auto second = td::InputGroupCallId(parse_i64(tokens, 3), parse_i64(tokens, 4));
      std::printf("eq eq=%d ne=%d ident=%d\n", first == second ? 1 : 0, first != second ? 1 : 0,
                  first.is_identical(second) ? 1 : 0);
    } else if (command == "tl") {
      auto id = parse_i64(tokens, 1);
      auto hash = parse_i64(tokens, 2);
      auto value = td::InputGroupCallId(id, hash);
      ApiInputGroupCall object(std::move(value.get_input_group_call()));
      auto back = td::InputGroupCallId(object);
      std::printf("tl id=%lld hash=%lld backid=%lld backhash=%lld\n", static_cast<long long>(id),
                  static_cast<long long>(hash), static_cast<long long>(back.get_group_call_id()),
                  static_cast<long long>(wire_access_hash(back)));
    } else if (command == "tlslug") {
      ApiInputGroupCall object = td::telegram_api::make_object<td::telegram_api::inputGroupCallSlug>("slug");
      auto value = td::InputGroupCallId(object);
      std::printf("tlslug id=%lld hash=%lld valid=%d print=%s\n", static_cast<long long>(value.get_group_call_id()),
                  static_cast<long long>(wire_access_hash(value)), value.is_valid() ? 1 : 0, render(value).c_str());
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  std::fflush(stdout);
  return 0;
}