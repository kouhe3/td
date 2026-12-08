// Oracle for `td/telegram/WebAppOpenParameters.cpp`, driven by a script:
//
//   web_app_open_parameters_probe <script.txt>
//
// Commands: `params <mode> <name-hex>` and `null`. `mode` is
// `-` (no mode), `compact`, `fullsize` or `fullscreen`; the name is hex, so
// invalid UTF-8 and control characters can be fed.
//
// Build:
//
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/web_app_open_parameters_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/tdutils/libtdutils.a
//   C:/projects/td/.td-build/tdactor/libtdactor.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/web_app_open_parameters_probe.exe
//
// Facts this probe encodes (docs/facts.md F406): a null parameter object leaves
// every field at its default; the mode is a three-way switch where `FullSize`
// sets neither flag; and `clean_input_string` either rewrites or clears the
// application name (the probe prints it as hex so the rewriting is visible).

#include "td/telegram/WebAppOpenParameters.h"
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

std::string to_hex(const std::string &text) {
  if (text.empty()) {
    return "-";
  }
  static const char *digits = "0123456789abcdef";
  std::string result;
  result.reserve(text.size() * 2);
  for (unsigned char byte : text) {
    result.push_back(digits[byte >> 4]);
    result.push_back(digits[byte & 15]);
  }
  return result;
}

std::string from_hex(Slice token) {
  if (token == "-") {
    return std::string();
  }
  std::string result;
  result.reserve(token.size() / 2);
  for (size_t i = 0; i + 1 < token.size(); i += 2) {
    auto digit = [](char c) -> int {
      if (c >= '0' && c <= '9') return c - '0';
      if (c >= 'a' && c <= 'f') return c - 'a' + 10;
      return c - 'A' + 10;
    };
    auto byte = static_cast<unsigned char>(digit(token[i]) * 16 + digit(token[i + 1]));
    result.push_back(static_cast<char>(byte));
  }
  return result;
}

const char *render_mode(const td::WebAppOpenParameters &parameters) {
  if (parameters.is_full_screen()) {
    return "fullscreen";
  }
  if (parameters.is_compact()) {
    return "compact";
  }
  return "plain";
}

td::td_api::object_ptr<td::td_api::WebAppOpenMode> make_mode(Slice name) {
  using namespace td::td_api;
  if (name == "-") return nullptr;
  if (name == "compact") return make_object<webAppOpenModeCompact>();
  if (name == "fullsize") return make_object<webAppOpenModeFullSize>();
  if (name == "fullscreen") return make_object<webAppOpenModeFullScreen>();
  std::fprintf(stderr, "bad mode\n");
  std::exit(2);
}

// stdout is unbuffered (`_IONBF` below) so an abort cannot swallow earlier
// lines, and a 35000-byte name is 70 KB of hex - one `printf("%s")` of that is
// 70 K unbuffered writes. Emit the head, then the hex in a single `fwrite`.
void print_name(const char *command, const td::WebAppOpenParameters &object) {
  std::printf("%s mode=%s compact=%d full=%d name=", command, render_mode(object),
              static_cast<int>(object.is_compact()), static_cast<int>(object.is_full_screen()));
  std::string name_hex = to_hex(object.get_application_name());
  std::fwrite(name_hex.data(), 1, name_hex.size(), stdout);
  std::fputc('\n', stdout);
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: web_app_open_parameters_probe <script.txt>\n");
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
    if (command == "params") {
      auto parameters = td::td_api::make_object<td::td_api::webAppOpenParameters>();
      parameters->mode_ = make_mode(tokens[1]);
      parameters->application_name_ = from_hex(tokens[2]);
      td::WebAppOpenParameters object(std::move(parameters));
      print_name("params", object);
    } else if (command == "null") {
      td::WebAppOpenParameters object(nullptr);
      print_name("null", object);
    } else {
      std::fprintf(stderr, "unknown command %s\n", command.str().c_str());
      return 2;
    }
  }
  return 0;
}