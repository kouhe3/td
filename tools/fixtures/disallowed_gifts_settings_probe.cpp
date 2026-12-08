// Oracle for `td/telegram/DisallowedGiftsSettings.{h,cpp}`, driven by a script:
//
//   disallowed_gifts_settings_probe <script.txt>
//
// Commands:
//   `td <bits>`      build from `td_api::acceptedGiftTypes` (bit set = allowed),
//                    then print the accepted object, the print string and
//                    `is_default()`;
//   `api <bits>`     build from `telegram_api::disallowedGiftsSettings`
//                    (bit set = disallowed) and print the same;
//   `nothing`        `allow_nothing()`;
//   `plain`          the default constructor;
//   `eq <bits1> <bits2>`  equality of two `td`-built settings.
// Bit order for both: 0 unlimited, 1 limited, 2 unique, 3 premium, 4 from channels.
//
// Build:
//
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/disallowed_gifts_settings_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/tdutils/libtdutils.a
//   C:/projects/td/.td-build/tdactor/libtdactor.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/disallowed_gifts_settings_probe.exe
//
// Facts this probe encodes (docs/facts.md F410): the `acceptedGiftTypes`
// constructor **inverts** every flag, and `get_accepted_gift_types_object`
// passes them in the object's field order `(unlimited, limited, unique,
// from_channels, premium)` — note `from_channels` before `premium`, while the
// print string and `==` use `(unlimited, limited, unique, premium,
// from_channels)`. Getting that pair swapped is invisible in a bitmask but
// visible here because the two are printed under their own names.

#include "td/telegram/DisallowedGiftsSettings.h"
#include "td/telegram/td_api.h"
#include "td/telegram/telegram_api.h"

#include "td/utils/Slice.h"
#include "td/utils/StringBuilder.h"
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

/// From `td_api::acceptedGiftTypes`, set **by field name**. The five characters
/// are in the object's own order: unlimited, limited, unique, from channels,
/// premium.
td::DisallowedGiftsSettings from_td(Slice flags) {
  auto types = td::td_api::make_object<td::td_api::acceptedGiftTypes>();
  types->unlimited_gifts_ = flags[0] == '1';
  types->limited_gifts_ = flags[1] == '1';
  types->upgraded_gifts_ = flags[2] == '1';
  types->gifts_from_channels_ = flags[3] == '1';
  types->premium_subscription_ = flags[4] == '1';
  return td::DisallowedGiftsSettings(types);
}

/// From `telegram_api::disallowedGiftsSettings`, set by field name. The five
/// characters are: unlimited, limited, unique, premium, from channels.
td::DisallowedGiftsSettings from_api(Slice flags) {
  auto settings = td::telegram_api::make_object<td::telegram_api::disallowedGiftsSettings>();
  settings->disallow_unlimited_stargifts_ = flags[0] == '1';
  settings->disallow_limited_stargifts_ = flags[1] == '1';
  settings->disallow_unique_stargifts_ = flags[2] == '1';
  settings->disallow_premium_gifts_ = flags[3] == '1';
  settings->disallow_stargifts_from_channels_ = flags[4] == '1';
  return td::DisallowedGiftsSettings(std::move(settings));
}

std::string render(const td::DisallowedGiftsSettings &settings) {
  td::StringBuilder sb;
  sb << settings;
  return sb.as_cslice().str();
}

/// The five named flags of the accepted object, in the object's own order.
std::string accepted(const td::DisallowedGiftsSettings &settings) {
  auto object = settings.get_accepted_gift_types_object();
  return std::string("unlimited=") + (object->unlimited_gifts_ ? "1" : "0") + " limited=" +
         (object->limited_gifts_ ? "1" : "0") + " unique=" + (object->upgraded_gifts_ ? "1" : "0") + " fromchannels=" +
         (object->gifts_from_channels_ ? "1" : "0") + " premium=" + (object->premium_subscription_ ? "1" : "0");
}

std::string input(const td::DisallowedGiftsSettings &settings) {
  auto object = settings.get_input_disallowed_gifts_settings();
  if (object == nullptr) {
    return "input=null";
  }
  return std::string("input=0b") + (object->disallow_unlimited_stargifts_ ? "1" : "0") +
         (object->disallow_limited_stargifts_ ? "1" : "0") + (object->disallow_unique_stargifts_ ? "1" : "0") +
         (object->disallow_premium_gifts_ ? "1" : "0") + (object->disallow_stargifts_from_channels_ ? "1" : "0");
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: disallowed_gifts_settings_probe <script.txt>\n");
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
    if (command == "td") {
      auto settings = from_td(tokens[1]);
      std::printf("td flags=%.*s %s default=%d print=%s %s\n", static_cast<int>(tokens[1].size()), tokens[1].begin(),
                  accepted(settings).c_str(),
                  static_cast<int>(settings.is_default()), render(settings).c_str(), input(settings).c_str());
    } else if (command == "api") {
      auto settings = from_api(tokens[1]);
      std::printf("api flags=%.*s %s default=%d print=%s %s\n", static_cast<int>(tokens[1].size()), tokens[1].begin(),
                  accepted(settings).c_str(),
                  static_cast<int>(settings.is_default()), render(settings).c_str(), input(settings).c_str());
    } else if (command == "nothing") {
      auto settings = td::DisallowedGiftsSettings::allow_nothing();
      std::printf("nothing %s default=%d print=%s %s\n", accepted(settings).c_str(),
                  static_cast<int>(settings.is_default()), render(settings).c_str(), input(settings).c_str());
    } else if (command == "plain") {
      td::DisallowedGiftsSettings settings;
      std::printf("plain %s default=%d print=%s %s\n", accepted(settings).c_str(),
                  static_cast<int>(settings.is_default()), render(settings).c_str(), input(settings).c_str());
    } else if (command == "eq") {
      auto left = from_td(tokens[1]);
      auto right = from_td(tokens[2]);
      std::printf("eq=%d ne=%d\n", static_cast<int>(left == right), static_cast<int>(left != right));
    } else {
      std::fprintf(stderr, "unknown command %s\n", command.str().c_str());
      return 2;
    }
  }
  return 0;
}