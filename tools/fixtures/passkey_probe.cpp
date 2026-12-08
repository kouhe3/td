// Oracle for `td/telegram/Passkey.{h,cpp}`, driven by a script.
// No Td, no actor, no clock -- the face is a five-field copy and one guard:
//
//   1. the constructor copies `id_`, `name_`, `added_date_` (= `passkey->date_`),
//      `last_usage_date_` and `software_custom_emoji_id_` (=
//      `passkey->software_emoji_id_`) verbatim, in that order;
//   2. then runs `if (!software_custom_emoji_id_.is_valid() &&
//      software_custom_emoji_id_ != CustomEmojiId()) { LOG(ERROR); reset; }`.
//      `is_valid()` is `id != 0` and `CustomEmojiId()` is `id == 0`, so with
//      `A = is_valid()` the condition is `!A && A`: the guard is always false
//      and every id -- 0, 1, -1, INT64_MIN, INT64_MAX -- passes through with
//      no reset. Its dual is NOT equivalent: `&&` -> `||` gives the tautology
//      `!A || A`, which resets every id; the equivalent mutation to record is
//      deleting the branch, not dualizing it.
//
// There is no CHECK/UNREACHABLE on this path (the guard only LOG(ERROR)s when
// it fires, and it cannot fire), so `--check` has no abort pair to compare and
// the channel is deliberately empty in the instrument.
//
// Commands (stdin via a script file, one command per line; `#` and blank lines
// are skipped):
//   pk <hex id> <hex name> <added> <used> <emoji>
//
// `<hex id>` / `<hex name>` are lowercase hex, one byte per two digits; `-` is
// the empty string. Both are printed back as hex so non-ASCII and NUL bytes are
// exact. `<added>` / `<used>` are int32 literals, `<emoji>` an int64 literal.
//
// Output (one line per command, stdout only; the LOG(ERROR) text would go to
// stderr and is not part of the criteria):
//   pk id=<hex> name=<hex> added=<v> used=<v> emoji=<v> obj=<int32 class id>
//      outid=<hex> outname=<hex> outadded=<v> outused=<v> outemoji=<v>
//
// `id=`..`emoji=` and `obj=` come from the first `get_passkey_object()` call;
// `out*=` from a second one. The getter is const and copies, so the two groups
// must agree -- the second read is how the lane would catch a mutating getter.
// The object's fields are the only observable view of the five members, so both
// groups are read through it.
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/passkey_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/passkey_probe.exe

#include "td/telegram/Passkey.h"

#include "td/telegram/td_api.h"
#include "td/telegram/telegram_api.h"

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

// strtoll, not to_integer: the corpus contains INT64_MIN/MAX and INT32_MAX.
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
    std::fprintf(stderr, "odd-length hex string\n");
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

td::telegram_api::object_ptr<td::telegram_api::passkey> make_api_passkey(const std::string &id,
                                                                        const std::string &name, td::int32 added,
                                                                        td::int32 used, td::int64 emoji) {
  // `telegram_api::passkey` is `final` with a default constructor only (its
  // field-taking constructor does not exist), so build it field by field. These
  // are plain `string` members: assigning raw bytes bypasses the
  // `TlBufferParser` string sanitizing that a dummy-TL fetch would apply, so
  // NUL and invalid UTF-8 survive into the face untouched.
  auto passkey = td::telegram_api::make_object<td::telegram_api::passkey>();
  passkey->id_ = id;
  passkey->name_ = name;
  passkey->date_ = added;
  passkey->last_usage_date_ = used;
  passkey->software_emoji_id_ = emoji;
  return passkey;
}

void print_hex(const std::string &bytes) {
  for (char c : bytes) {
    std::printf("%02x", static_cast<unsigned>(static_cast<unsigned char>(c)));
  }
}

void print_passkey(const td::Passkey &passkey) {
  auto first = passkey.get_passkey_object();
  auto second = passkey.get_passkey_object();
  // The generated `get_id()` override is private; call the public TlObject one
  // so the printed id is the virtual, dynamic one.
  std::printf("pk id=");
  print_hex(first->id_);
  std::printf(" name=");
  print_hex(first->name_);
  std::printf(" added=%d used=%d emoji=%lld obj=%d outid=", static_cast<int>(first->addition_date_),
              static_cast<int>(first->last_usage_date_),
              static_cast<long long>(first->software_icon_custom_emoji_id_),
              static_cast<int>(static_cast<const td::TlObject &>(*first).get_id()));
  print_hex(second->id_);
  std::printf(" outname=");
  print_hex(second->name_);
  std::printf(" outadded=%d outused=%d outemoji=%lld\n", static_cast<int>(second->addition_date_),
              static_cast<int>(second->last_usage_date_),
              static_cast<long long>(second->software_icon_custom_emoji_id_));
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: passkey_probe <script.txt>\n");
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
    if (command == "pk") {
      if (tokens.size() != 6) {
        std::fprintf(stderr, "bad pk command\n");
        return 2;
      }
      auto id = decode_hex(tokens[1]);
      auto name = decode_hex(tokens[2]);
      auto added = parse_i32(tokens[3]);
      auto used = parse_i32(tokens[4]);
      auto emoji = static_cast<td::int64>(parse_i64(tokens[5]));
      td::Passkey passkey(make_api_passkey(id, name, added, used, emoji));
      print_passkey(passkey);
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  std::fflush(stdout);
  return 0;
}