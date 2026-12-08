// Oracle for `td/telegram/GroupCallJoinParameters.{h,cpp}`, driven by a script.
// No Td, no actor, no clock -- the face is one pure function returning
// `Result<GroupCallJoinParameters>`, and the branch order is the whole subject:
//
//   1. `parameters == nullptr` -- with `!allow_empty` a 400 "Join parameters
//      must be non-empty", with `allow_empty` an all-default success;
//   2. otherwise `clean_input_string(parameters->payload_)` MUTATES the payload
//      in place (control bytes 0..=0x20 except '\n' become ' ', '\r' is
//      dropped, U+2028..U+202E and U+0333/U+033F/U+034A are removed, U+200E/
//      U+200F runs fold into U+200C) and returns false for invalid UTF-8 ->
//      400 "Strings must be encoded in UTF-8", independent of `allow_empty`;
//   3. THEN `payload_.empty() || audio_source_id_ == 0` -- with `!allow_empty`
//      the same 400 "Join parameters must be non-empty", with `allow_empty` an
//      all-default success. Cleaning runs first, so a payload made only of
//      '\r' / U+2028..U+202E / U+0333,U+033F,U+034A is empty at this point;
//   4. otherwise the four fields are copied: the CLEANED payload, then
//      `audio_source_`, `is_muted_`, `is_my_video_enabled_`.
//
// There is no CHECK/UNREACHABLE on any path (the function only returns a
// Status), so `--check` has no abort pair to compare and the channel is
// deliberately empty in the instrument.
//
// Commands (stdin via a script file, one command per line; `#` and blank lines
// are skipped):
//   gjp <hex payload> <audio i32> <muted 0|1> <video 0|1> <allow 0|1>
//       build telegram_api::groupCallJoinParameters with exactly those bytes and
//       values, then call get_group_call_join_parameters(object, allow_empty)
//   gjpnull <allow 0|1>
//       call get_group_call_join_parameters(nullptr, allow_empty)
//
// `<hex payload>` is lowercase hex, one byte per two digits; `-` is empty. The
// payload is printed back as hex, so non-ASCII, NUL and invalid-UTF-8 bytes are
// exact.
//
// Output (one line per command, stdout only):
//   gjp ok=1 payload=<hex> audio=<v> muted=<0|1> video=<0|1>
//   gjp err code=<c> msg=<text>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils
//   tools/fixtures/group_call_join_parameters_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/group_call_join_parameters_probe.exe

#include "td/telegram/GroupCallJoinParameters.h"

#include "td/telegram/td_api.h"

#include "td/utils/Slice.h"
#include "td/utils/misc.h"

#include <cstdio>
#include <cstdlib>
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

// strtoll, not to_integer: the corpus contains INT32_MIN/MAX, whose magnitude
// does not fit in a positive 32-bit accumulator.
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
    std::fprintf(stderr, "odd-length hex token\n");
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

bool parse_flag(Slice token) {
  if (token != "0" && token != "1") {
    std::fprintf(stderr, "bad flag token\n");
    std::exit(2);
  }
  return token == "1";
}

void print_hex(const std::string &bytes) {
  for (char c : bytes) {
    std::printf("%02x", static_cast<unsigned>(static_cast<unsigned char>(c)));
  }
}

void print_result(const td::Result<td::GroupCallJoinParameters> &result) {
  if (result.is_error()) {
    const auto &status = result.error();
    std::printf("gjp err code=%d msg=%s\n", static_cast<int>(status.code()), status.message().str().c_str());
    return;
  }
  const auto &parameters = result.ok_ref();
  std::printf("gjp ok=1 payload=");
  print_hex(parameters.payload_);
  std::printf(" audio=%d muted=%d video=%d\n", static_cast<int>(parameters.audio_source_),
              static_cast<int>(parameters.is_muted_), static_cast<int>(parameters.is_my_video_enabled_));
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: group_call_join_parameters_probe <script.txt>\n");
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
    if (command == "gjp") {
      if (tokens.size() != 6) {
        std::fprintf(stderr, "bad gjp command\n");
        return 2;
      }
      auto payload = decode_hex(tokens[1]);
      auto audio_source_id = parse_i32(tokens[2]);
      bool is_muted = parse_flag(tokens[3]);
      bool is_my_video_enabled = parse_flag(tokens[4]);
      bool allow_empty = parse_flag(tokens[5]);

      auto parameters = td::make_tl_object<td::td_api::groupCallJoinParameters>();
      parameters->payload_ = std::move(payload);
      parameters->audio_source_id_ = audio_source_id;
      parameters->is_muted_ = is_muted;
      parameters->is_my_video_enabled_ = is_my_video_enabled;

      print_result(
          td::GroupCallJoinParameters::get_group_call_join_parameters(std::move(parameters), allow_empty));
    } else if (command == "gjpnull") {
      if (tokens.size() != 2) {
        std::fprintf(stderr, "bad gjpnull command\n");
        return 2;
      }
      bool allow_empty = parse_flag(tokens[1]);
      print_result(td::GroupCallJoinParameters::get_group_call_join_parameters(nullptr, allow_empty));
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  std::fflush(stdout);
  return 0;
}