// Oracle for `td/telegram/DialogAdministrator.{h,cpp}` (the 36-line .cpp),
// driven by a script. No Td, no actor, no clock, no network: every command
// builds a `DialogParticipantStatus` from its public factories and then
// constructs `DialogAdministrator(UserId, const DialogParticipantStatus &)`,
// which does `CHECK(status.is_administrator())` and copies four fields.
//
//   dialog_administrator_probe <script.txt>
//   dialog_administrator_probe --check <case>    one fixed case per process:
//     nonadmin   Member(0, "") status -> ctor's CHECK(is_administrator())  ABORTS
//
// Commands:
//   adm <user id> <mode> <hex rank> <editable 0|1>
//       mode=creator  -> DialogParticipantStatus::Creator(true, false, rank)
//       mode=admin    -> DialogParticipantStatus(editable,
//                            chatAdminRights{change_info_, other_} , rank,
//                            ChannelType::Unknown)
//       `<hex rank>` is the rank as even-length lowercase/uppercase hex, or `-`
//       for the empty string. `<editable>` is passed to the admin ctor only (see
//       below).
//       -> `adm user=<v> rank=<hex> creator=<0|1> edited=<0|1> print=<text>`
//          where the four values are read back through the getters and
//          `print=` is `StringBuilder << administrator`.
//
// Measured behaviour this probe encodes:
//   * the ctor copies `status.get_rank()` and `status.is_creator()` verbatim,
//     and `status.can_be_edited()`;
//   * `Creator(...)` has no can_be_edited parameter and never sets
//     CAN_BE_EDITED, so every `creator` row prints `edited=0` whatever the
//     script's `<editable>` token says -- the token is dead on that arm;
//   * `Administrator(...)` sets CAN_BE_EDITED from its `can_be_edited` bool, so
//     `admin` rows print `edited=<editable>`;
//   * the ctor never touches `user_id_.is_valid()`: `adm 0 ...` constructs and
//     prints `user=0`; `CHECK(user_id_.is_valid())` lives only in
//     `get_chat_administrator_object`, behind a `UserManager`, i.e. outside this
//     lane. Therefore the pre-registered `--check baduser` arm is UNREACHABLE
//     from the ctor and is dropped to `unmeasured` rather than faked.
//   * `get_chat_administrator_object(const UserManager *)` is BLOCKED: it needs
//     a live UserManager (and its `CHECK(user_manager != nullptr)` plus
//     `get_user_id_object`), which this probe cannot construct. Not measured
//     anywhere in this lane.
//
// Build from the repo root against a configured C:/projects/td/.td-build. The lane
// needs `DialogParticipant.cpp`, which drags in TdDb/Binlog/Sqlite, so
// tddb/libtddb.a and sqlite/libtdsqlite.a are in the group as well:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/dialog_administrator_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/dialog_administrator_probe.exe

#include "td/telegram/DialogAdministrator.h"

#include "td/telegram/ChannelType.h"
#include "td/telegram/DialogParticipant.h"
#include "td/telegram/UserId.h"
#include "td/telegram/telegram_api.h"

#include "td/utils/Slice.h"
#include "td/utils/StringBuilder.h"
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

int hex_digit(char c) {
  if (c >= '0' && c <= '9') {
    return c - '0';
  }
  if (c >= 'a' && c <= 'f') {
    return c - 'a' + 10;
  }
  if (c >= 'A' && c <= 'F') {
    return c - 'A' + 10;
  }
  std::fprintf(stderr, "bad hex digit\n");
  std::exit(2);
}

td::string parse_hex(Slice token) {
  if (token == "-") {
    return td::string();
  }
  if (token.size() % 2 != 0) {
    std::fprintf(stderr, "odd hex length\n");
    std::exit(2);
  }
  td::string out;
  out.reserve(token.size() / 2);
  for (size_t i = 0; i < token.size(); i += 2) {
    out.push_back(static_cast<char>((hex_digit(token[i]) << 4) | hex_digit(token[i + 1])));
  }
  return out;
}

std::string to_hex(const td::string &bytes) {
  static const char digits[] = "0123456789abcdef";
  std::string out;
  out.reserve(bytes.size() * 2);
  for (auto c : bytes) {
    auto byte = static_cast<unsigned char>(c);
    out.push_back(digits[byte >> 4]);
    out.push_back(digits[byte & 0x0F]);
  }
  return out;
}

// One non-zero right is required: `Administrator()` maps an empty
// AdministratorRights back to `Member`, which would abort the ctor instead of
// exercising it. change_info_ -> CAN_CHANGE_INFO_AND_SETTINGS and
// other_ -> CAN_MANAGE_DIALOG, both inside ALL_ADMINISTRATOR_RIGHTS.
td::telegram_api::object_ptr<td::telegram_api::chatAdminRights> make_admin_rights() {
  auto rights = td::telegram_api::make_object<td::telegram_api::chatAdminRights>();
  rights->change_info_ = true;
  rights->other_ = true;
  return rights;
}

td::DialogParticipantStatus make_status(Slice mode, td::string rank, bool editable) {
  if (mode == "creator") {
    return td::DialogParticipantStatus::Creator(true, false, std::move(rank));
  }
  if (mode == "admin") {
    return td::DialogParticipantStatus(editable, make_admin_rights(), std::move(rank), td::ChannelType::Unknown);
  }
  std::fprintf(stderr, "bad mode\n");
  std::exit(2);
}

std::string render(const td::DialogAdministrator &administrator) {
  td::StringBuilder sb;
  sb << administrator;
  return sb.as_cslice().str();
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc == 3 && std::strcmp(argv[1], "--check") == 0) {
    Slice check_case(argv[2]);
    std::printf("before\n");
    std::fflush(stdout);
    if (check_case == "nonadmin") {
      auto status = td::DialogParticipantStatus::Member(0, "");
      td::DialogAdministrator administrator(td::UserId(static_cast<td::int64>(42)), status);
      std::printf("after=%s\n", render(administrator).c_str());
    } else {
      std::fprintf(stderr, "unknown check case\n");
      return 2;
    }
    std::fflush(stdout);
    return 0;
  }
  if (argc != 2) {
    std::fprintf(stderr, "usage: dialog_administrator_probe <script.txt>\n");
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
    if (command == "adm") {
      if (tokens.size() != 5) {
        std::fprintf(stderr, "adm needs 4 arguments\n");
        return 2;
      }
      auto user_id = td::to_integer<td::int64>(tokens[1]);
      auto rank = parse_hex(tokens[3]);
      bool editable = tokens[4] == "1";
      auto status = make_status(tokens[2], rank, editable);
      td::DialogAdministrator administrator(td::UserId(user_id), status);
      std::printf("adm user=%lld rank=%s creator=%d edited=%d print=%s\n",
                  static_cast<long long>(administrator.get_user_id().get()),
                  to_hex(administrator.get_rank()).c_str(), static_cast<int>(administrator.is_creator()),
                  static_cast<int>(administrator.can_be_edited()), render(administrator).c_str());
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  std::fflush(stdout);
  return 0;
}