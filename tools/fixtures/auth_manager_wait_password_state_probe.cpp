// Oracle for `td::AuthManager::WaitPasswordState`
// (`td/telegram/AuthManager.h:144-158`) and its `store`/`parse` templates
// (`td/telegram/AuthManager.hpp:15-43`).
//
// Wire: **no flag word**. Ten fields in this order --
//   the TL string `current_client_salt_`,
//   the TL string `current_server_salt_`,
//   the int32 `srp_g_`,
//   the TL string `srp_p_`,
//   the TL string `srp_B_`,
//   the int64 `srp_id_`,
//   the TL string `hint_`,
//   the int32-shaped bool `has_recovery_` (0/1 stored, any nonzero parses true),
//   the TL string `email_address_pattern_`,
//   the int32-shaped bool `has_secure_values_`.
//
// The default object is 44 bytes: six empty TL string headers (24), the int32,
// the int64 and the two booleans. Nothing validates, nothing CHECKs and there
// is no version branch, so no abort pair and a bare `td::TlParser` is enough.
// `store(bool)` writes an int32 0/1 and `parse(bool)` reads `fetch_int() != 0`,
// so a non-canonical int32 normalizes to 1 on restore. The nested struct is
// private: `-fno-access-control` required. No `Td`, no actor.
//
// Commands (blank lines and '#' comments skipped):
//   st <client-salt> <server-salt> <g int32> <p> <B> <srp-id int64> <hint> <recovery 0|1> <email-pattern> <secure-values 0|1>
//   p <wire-hex>
//
// Strings are plain text or `hex-<bytes>`; `-` is the empty string.
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> cs=<hex> ss=<hex> g=<n> p=<hex> b=<hex> id=<n> hint=<hex> recovery=<0|1> email=<hex> secure=<0|1> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/auth_manager_wait_password_state_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/auth_manager_wait_password_state_probe.exe

#include "td/telegram/AuthManager.h"
#include "td/telegram/AuthManager.hpp"

#include "td/utils/Slice.h"
#include "td/utils/common.h"
#include "td/utils/misc.h"
#include "td/utils/tl_helpers.h"
#include "td/utils/tl_parsers.h"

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

using WaitPasswordState = td::AuthManager::WaitPasswordState;

string read_all(const char *path) {
  std::ifstream in(path, std::ios::binary);
  if (!in) {
    std::fprintf(stderr, "cannot open %s\n", path);
    std::exit(2);
  }
  return string(std::string((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>()));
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
  std::string text = token.str();
  char *end = nullptr;
  long long value = std::strtoll(text.c_str(), &end, 10);
  if (end == text.c_str() || *end != '\0') {
    std::fprintf(stderr, "bad integer token\n");
    std::exit(2);
  }
  return static_cast<td::int64>(value);
}

td::int32 parse_i32(Slice token) {
  return static_cast<td::int32>(parse_i64(token));
}

string hex_bytes(const string &bytes) {
  static const char *digits = "0123456789abcdef";
  string result;
  result.reserve(bytes.size() * 2);
  for (auto byte : bytes) {
    auto value = static_cast<unsigned char>(byte);
    result.push_back(digits[value >> 4]);
    result.push_back(digits[value & 15]);
  }
  return result;
}

// `rust/src/script_tokens.rs`'s `parse_name`: plain bytes or `hex-<bytes>`.
std::string parse_name(Slice token) {
  if (token == "-") {
    return std::string();
  }
  if (token.size() > 4 && token.substr(0, 4) == "hex-") {
    auto hex = token.substr(4);
    if (hex.size() % 2 != 0) {
      std::fprintf(stderr, "odd-length hex token\n");
      std::exit(2);
    }
    std::string result;
    result.reserve(hex.size() / 2);
    for (size_t i = 0; i < hex.size(); i += 2) {
      auto digit = [](char c) -> int {
        if (c >= '0' && c <= '9') {
          return c - '0';
        }
        if (c >= 'a' && c <= 'f') {
          return c - 'a' + 10;
        }
        std::fprintf(stderr, "bad hex digit\n");
        std::exit(2);
      };
      result.push_back(static_cast<char>((digit(hex[i]) << 4) | digit(hex[i + 1])));
    }
    return result;
  }
  return token.str();
}

string decode_hex(Slice token) {
  if (token == "-") {
    return string();
  }
  if (token.size() % 2 != 0) {
    std::fprintf(stderr, "odd-length hex token\n");
    std::exit(2);
  }
  string result;
  result.reserve(token.size() / 2);
  for (size_t i = 0; i < token.size(); i += 2) {
    auto digit = [](char c) -> int {
      if (c >= '0' && c <= '9') {
        return c - '0';
      }
      if (c >= 'a' && c <= 'f') {
        return c - 'a' + 10;
      }
      std::fprintf(stderr, "bad hex digit\n");
      std::exit(2);
    };
    result.push_back(static_cast<char>((digit(token[i]) << 4) | digit(token[i + 1])));
  }
  return result;
}

WaitPasswordState build_state(const vector<Slice> &tokens) {
  if (tokens.size() != 11) {
    std::fprintf(stderr, "st wants 10 arguments, got %zu\n", tokens.size() - 1);
    std::exit(2);
  }
  WaitPasswordState state;
  state.current_client_salt_ = parse_name(tokens[1]);
  state.current_server_salt_ = parse_name(tokens[2]);
  state.srp_g_ = parse_i32(tokens[3]);
  state.srp_p_ = parse_name(tokens[4]);
  state.srp_B_ = parse_name(tokens[5]);
  state.srp_id_ = parse_i64(tokens[6]);
  state.hint_ = parse_name(tokens[7]);
  state.has_recovery_ = tokens[8] == "1";
  state.email_address_pattern_ = parse_name(tokens[9]);
  state.has_secure_values_ = tokens[10] == "1";
  return state;
}

void parse_and_print(Slice raw) {
  td::TlParser parser{raw};
  WaitPasswordState state;
  td::parse(state, parser);
  parser.fetch_end();
  long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
  auto restore = td::serialize(state);
  std::printf(
      "p ok=%d errpos=%lld left=%zu cs=%s ss=%s g=%d p=%s b=%s id=%lld hint=%s recovery=%d email=%s secure=%d "
      "restore=%s\n",
      static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
      hex_bytes(state.current_client_salt_).c_str(), hex_bytes(state.current_server_salt_).c_str(), state.srp_g_,
      hex_bytes(state.srp_p_).c_str(), hex_bytes(state.srp_B_).c_str(), static_cast<long long>(state.srp_id_),
      hex_bytes(state.hint_).c_str(), static_cast<int>(state.has_recovery_),
      hex_bytes(state.email_address_pattern_).c_str(), static_cast<int>(state.has_secure_values_),
      hex_bytes(restore).c_str());
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: auth_manager_wait_password_state_probe <script.txt>\n");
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
      auto bytes = td::serialize(build_state(tokens));
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      if (tokens.size() != 2) {
        std::fprintf(stderr, "p wants a wire\n");
        return 2;
      }
      parse_and_print(decode_hex(tokens[1]));
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}