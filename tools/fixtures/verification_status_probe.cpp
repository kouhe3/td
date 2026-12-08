// Oracle for `td/telegram/VerificationStatus.{h,cpp}`, driven by a script.
// No Td, no actor, no clock -- the whole file is one predicate and one
// `td_api::make_object<td_api::verificationStatus>` call, and the `td`
// parameter is unused, so the probe passes `nullptr`.
//
//   verification_status_probe <script.txt>
//
// Commands:
//   vs <is_verified 0|1> <is_scam 0|1> <is_fake 0|1> <custom emoji id int64>
//       get_verification_status_object(nullptr, v, s, f, CustomEmojiId(id))
//
// Output, one line per command:
//   vs v=<0|1> s=<0|1> f=<0|1> emoji=<int64> obj=null
//   vs v=<0|1> s=<0|1> f=<0|1> emoji=<int64> obj=<verificationStatus::ID>
//      outv=<0|1> outs=<0|1> outf=<0|1> custom=<int64>
// The second form reads the four td_api fields back from the returned object,
// so a predicate that kept its decision but mangled a field would show up.
//
// Measured behaviour this probe encodes:
//   * the null arm is exactly `!is_verified && !is_scam && !is_fake &&
//     !emoji.is_valid()`, and `CustomEmojiId::is_valid()` is `id != 0` -- only
//     a zero id is "absent", so a negative id still yields an object and is
//     stored unchanged;
//   * the object's fields are the four arguments, in order, without any
//     normalisation (a negative custom emoji id stays negative).
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/verification_status_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/verification_status_probe.exe

#include "td/telegram/CustomEmojiId.h"
#include "td/telegram/VerificationStatus.h"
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

long long as_ll(td::int64 value) {
  return static_cast<long long>(value);
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: verification_status_probe <script.txt>\n");
    return 2;
  }

  auto script = read_all(argv[1]);
  for (auto raw_line : td::full_split(Slice(script), '\n')) {
    auto line = trim_line(raw_line);
    if (line.empty() || line[0] == '#') {
      continue;
    }
    auto tokens = split_tokens(line);
    if (tokens[0] != "vs" || tokens.size() != 5) {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
    bool is_verified = tokens[1] == "1";
    bool is_scam = tokens[2] == "1";
    bool is_fake = tokens[3] == "1";
    auto emoji = parse_i64(tokens[4]);
    auto object = td::get_verification_status_object(nullptr, is_verified, is_scam, is_fake,
                                                     td::CustomEmojiId(emoji));
    std::printf("vs v=%d s=%d f=%d emoji=%lld", static_cast<int>(is_verified), static_cast<int>(is_scam),
                static_cast<int>(is_fake), as_ll(emoji));
    if (object == nullptr) {
      std::printf(" obj=null\n");
    } else {
      // verificationStatus::get_id is private in the generated class; read the
      // class id through the public TlObject base, i.e. from the returned
      // object's own vtable.
      auto id = static_cast<const td::TlObject *>(object.get())->get_id();
      std::printf(" obj=%d outv=%d outs=%d outf=%d custom=%lld\n", id,
                  static_cast<int>(object->is_verified_), static_cast<int>(object->is_scam_),
                  static_cast<int>(object->is_fake_),
                  as_ll(object->bot_verification_icon_custom_emoji_id_));
    }
  }
  std::fflush(stdout);
  return 0;
}