// Oracle for `td/telegram/ReferralProgramSortOrder.{h,cpp}`, driven by a script.
// No Td, no actor, no clock -- the whole file is one nullptr test and one
// switch over `enum class ReferralProgramSortOrder : int32
// { Profitability, Date, Revenue }` on `get_id()`.
//
//   referral_program_sort_order_probe <script.txt>
//   referral_program_sort_order_probe --check forge   one fixed case:
//     forge   get_referral_program_sort_order(object_ptr that really holds a
//             td_api::stickerTypeMask)                        UNREACHABLE
//
// Commands:
//   rso <0|1|2>   get_referral_program_sort_order over
//                 affiliateProgramSortOrderProfitability/CreationDate/Revenue
//   rsonull       get_referral_program_sort_order(object_ptr<...>())
//   rsoforge      the forged td_api object                       UNREACHABLE
//
// Measured behaviour this probe encodes:
//   * the nullptr arm is ReferralProgramSortOrder::Profitability (value 0);
//   * affiliateProgramSortOrderProfitability -> Profitability,
//     affiliateProgramSortOrderCreationDate -> Date,
//     affiliateProgramSortOrderRevenue -> Revenue (0, 1, 2 -- an injective
//     map, but not a re-derivation of the enum from the class declaration
//     order: Date and Revenue are independent rows);
//   * any other get_id() hits the `default:` UNREACHABLE, which a forged
//     object_ptr<AffiliateProgramSortOrder> holding a stickerTypeMask vtable
//     (get_id() -1765394796) reaches; the same construct aborts both sides
//     after the flushed `rsoforge` / `before` line.
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils
//   tools/fixtures/referral_program_sort_order_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/referral_program_sort_order_probe.exe

#include "td/telegram/ReferralProgramSortOrder.h"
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

using Order = td::ReferralProgramSortOrder;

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
  if (token == "0") {
    return 0;
  }
  if (token == "1") {
    return 1;
  }
  if (token == "2") {
    return 2;
  }
  std::fprintf(stderr, "bad sort order token\n");
  std::exit(2);
}

td::td_api::object_ptr<td::td_api::AffiliateProgramSortOrder> make_order_object(int index) {
  using namespace td::td_api;
  switch (index) {
    case 0:
      return make_object<affiliateProgramSortOrderProfitability>();
    case 1:
      return make_object<affiliateProgramSortOrderCreationDate>();
    default:
      return make_object<affiliateProgramSortOrderRevenue>();
  }
}

const char *render_order(Order order) {
  switch (order) {
    case Order::Profitability:
      return "Profitability";
    case Order::Date:
      return "Date";
    case Order::Revenue:
      return "Revenue";
  }
  return "?";
}

// An object_ptr<AffiliateProgramSortOrder> whose vtable is `stickerTypeMask`:
// get_id() returns -1765394796, which no arm of
// get_referral_program_sort_order knows.
Order forged_order() {
  using namespace td::td_api;
  auto mask = make_object<stickerTypeMask>();
  object_ptr<AffiliateProgramSortOrder> forged(
      reinterpret_cast<AffiliateProgramSortOrder *>(mask.release()));
  return td::get_referral_program_sort_order(forged);
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc == 3 && std::strcmp(argv[1], "--check") == 0) {
    Slice check_case(argv[2]);
    std::printf("before\n");
    std::fflush(stdout);
    if (check_case == "forge") {
      std::printf("after=%d\n", static_cast<int>(forged_order()));
    } else {
      std::fprintf(stderr, "unknown check case\n");
      return 2;
    }
    std::fflush(stdout);
    return 0;
  }
  if (argc != 2) {
    std::fprintf(stderr, "usage: referral_program_sort_order_probe <script.txt>\n");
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
    if (command == "rso") {
      int index = parse_index(tokens[1]);
      auto order = td::get_referral_program_sort_order(make_order_object(index));
      std::printf("rso n=%d enum=%d name=%s\n", index, static_cast<int>(order), render_order(order));
    } else if (command == "rsonull") {
      td::td_api::object_ptr<td::td_api::AffiliateProgramSortOrder> null_order;
      auto order = td::get_referral_program_sort_order(null_order);
      std::printf("rsonull enum=%d name=%s\n", static_cast<int>(order), render_order(order));
    } else if (command == "rsoforge") {
      std::printf("rsoforge\n");
      std::fflush(stdout);
      std::printf("rsoforge enum=%d\n", static_cast<int>(forged_order()));
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  std::fflush(stdout);
  return 0;
}