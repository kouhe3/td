# 判据定义域（coverage domain）

覆盖 `tdjson` C ABI 的 `td_execute` 路径（29 个同步 action + 全部 1114 个函数的参数解析）、客户端 lane（首次运行、第二次运行、未授权状态机、真实登录记录）与 binlog 存储面（读侧）。`measured` 需 test + fact；`unmeasured` 只占回流条件，不占 fact。

## 判定基座

判据来自实现的一份快照，不跟随上游日历：每条 gate 都对应下面这组 C++ 源码与 oracle 二进制，快照的 `commit` / `worktree_dirty` / `cpp_oracle_md5` 由 `uv run python tools/verify.py --json` 现场写入。

| 项 | 值 |
|---|---|
| C++ 基座 | `1b9efe84d6e9a2e2f6eadeeea32b0726d2b8c25d`（2026-11-23） |
| 上游最新（记账时） | `e7ac61dd69409c31b3c8c7367b33b07eecce701f`（2026-11-26），领先 18 提交，本轮不同步（F173） |
| oracle | `C:/tmp/td-build/libtdjson.dll`，md5 pin 在 `tools/tdjson_diff.py:54`；协议面与纯函数面另用 `C:/tmp/td-probe/*.exe` |
| 重实现 | 分支 `rust` 的 HEAD；`worktree_dirty=false` 时 commit 才代表被测源码 |

同步（`git merge upstream/master` + `ninja tdjson` + 重编探针 + 更新 md5 pin + 重跑 48 项 + 重新落快照）只在下列任一成立时触发：

1. 上游改动与本文件点名的源文件相交；
2. 上游改动 `td_api.tl` 的定义行，或 mime / emoji / country 数据表；
3. 新开 lane 的源文件已被上游改过。

其余情况只在 `docs/facts.md` 追加一条漂移记录（F173 是第一条）。

## 实体类 × 文本形态

实体类取自 `td/telegram/MessageEntity.cpp:1783-1810` 的 `find_entities` 调用序。

| 实体类 | ASCII | 非 ASCII / emoji | 边界（<4 字符 / 空文本） | blocker / 回流条件 |
|---|---|---|---|---|
| mention | measured（F005, F010） | measured（F007） | measured（F005, F010） | — |
| hashtag | measured（F009, F011） | measured（F007, F009） | measured（F014：`#b#` 否决、>256 截断） | — |
| botCommand | measured（F011） | measured（F051） | measured（F057：`/`、`/a`、`/a b`、`/1`、`/_`、`/@bot`、`/start@`、词前缀否决） | — |
| cashtag | measured（F011） | measured（F051） | measured（F051：`$btc` 小写拒收、`$ABCDEFGHI` 过长拒收） | — |
| bankCardNumber | measured（F011） | — | measured（F051：12–19 位逐长度，非 Luhn 拒收；F057：Visa/MC/Amex/UnionPay/MIR 的组织长度表与边界前缀 2220/2221/2720/2204/2205） | — |
| tonAddress | measured（F013, F015） | — | measured（F051：坏校验和、短串、raw `0:<hex>`） | — |
| url（含 tgUrl / mailto） | measured（F008） | measured（F051） | measured（F051：IPv6、超长 path、无协议形态） | — |
| emailAddress | measured（F008） | — | measured（F051：非 ASCII 本地部分与域名） | — |
| mediaTimestamp | measured（F011） | — | measured（F051：`59:59`/`60:00`/`1:60`/`99:99:99`/`0:00`/`1:2:3`） | — |

注：`#tag@username` 后缀形态已入 corpus（F011）；`$CASHTAG@username` 后缀由 F051 覆盖。

## action 面

| 项 | 状态 | blocker / 回流条件 |
|---|---|---|
| `getTextEntities` | measured（F004, F005, F008, F011, F014） | — |
| `checkQuickReplyShortcutName` | measured（F017, F051：非 ASCII、ZWNJ、32/33 字符） | — |
| `getCountryFlagEmoji` | measured（F017, F051：非 ASCII 两字节输入按**字节**判长度） | — |
| `testReturnError` | measured（F017, F018） | — |
| `getFileMimeType` | measured（F019, F051：非 ASCII、超长名、多点扩展名） | — |
| `getFileExtension` | measured（F019, F051：大小写、反向缺失 MIME、空串） | — |
| `cleanFileName` | measured（F021, F051：64/65 字符 stem、16/17 字符 ext、纯符号名） | — |
| `getTextEmojiRanges` | measured（F020, F051：孤立 ZWJ、不完整序列、双肤色、标签序列） | — |
| `getJsonValue` / `getJsonString` | measured（F022, F051：重复键、空白、成员缺 `value`、未知 `@type`；F054：非法 JSON 文案；F060：±DBL_MAX 溢出与下溢，17 条） | — |
| `getThemeParametersJsonString` | measured（F023, F051：越界与负颜色、空对象） | — |
| `getChatFolderDefaultIconName` | measured（F024, F051：include/exclude/pinned 交叉、空 title） | — |
| `getPushReceiverId` | measured（F025, F051：非对象 payload、`data` 非对象、`p`/`user_id` 类型错配） | — |
| `getOption` | measured（F027：`version` 与两种拒绝） | `commit_hash` 绑定构建时 HEAD，两侧各自烘焙 → 仓库前进即不同，不构成可判 cell（unmeasured） |
| `parseTextEntities` | measured（F028, F029, F030, F051：`<tg-time>`/`<tg-emoji>`、未闭合标签、version 0/缺省） | — |
| `parseMarkdown` / `getMarkdownText` | measured（F031–F034, F051：v3 roundtrip 自检与降级路径） | — |
| `searchStringsByPrefix` | measured（F035, F051：大小写、重复项并列次序；F057：18 组抽样；F062：U+0020–U+FFFF 全表 1,658,474 次比较零分歧） | — |
| 8 个日志类 action | measured（F036, F037, F038, F053, F059, F094；`SEQUENCE` 段 6 段 51 步，含隔离目录下的文件流、三条错误路径与 junction 路径；另加随机序列 20 段/444 步） | `addLogMessage` 的 level ≤ 0 会让 oracle abort（F093），不可判 |
| `getLanguagePackString` | measured（F039：三道校验 + 无库 404；F087：成功路径 27 条 cell——ordinary / pluralized / deleted / 版本有无 / 表名不匹配 / 打不开的库，fixture 由 `tools/gen_language_pack.py` 现场生成） | — |
| `searchQuote` | measured（F043, F051：负 offset / 越界长度实体、越界 quote_position） | — |
| `getPhoneNumberInfoSync` | measured（F041, F042, F051：`language_code` 无效，恒用内置 `en` 快照；`888` 前缀） | — |

## 请求层（29 个 action 共用）

`td/tl/tl_json.h` 的语义由全部同步 action 共享，单元格按「字段形态 × 期望类型」枚举。

| 项 | 状态 | blocker / 回流条件 |
|---|---|---|
| 缺失 / null 字段 → 默认值（`""` / 0 / null 对象） | measured（F046） | — |
| 类型错配文案：String / Number / Boolean / Array / Object 六种 `Expected X, but receive Y` | measured（F046） | — |
| int32 / int64 也接受 String 字面量；越界或脏字面量 → `Can't parse as an integer string "<literal>"` | measured（F046） | — |
| `@type`：缺失 / 未知字符串 / 未知构造号 / 已知但不同步 / 非 String-Integer | measured（F046, F047） | 数字形态只覆盖 `td_api.tl` 函数段（1114 条）内的构造号 |
| `@extra` 回显（含错误响应；数字保留原始字面量） | measured（F048） | — |
| 畸形 JSON 文本的 `json_decode` 报错文案（12 条消息 + 深度上限 + 尾部内容） | measured（F054） | — |
| 请求 / 字符串里的非法 UTF-8、孤立代理对（22 条 bytes cell，各 action 的拒绝文案逐条对齐） | measured（F063） | — |
| 全部 1114 个函数的参数解析（含 29 个同步 action）：按 TL 定义顺序、缺失/`null` 取默认、多余字段忽略 | measured（F081：1114 个 argument cell，MATCH 1528） | — |
| 嵌套对象：抽象类字段必须带 `@type`（缺失 / 未知两种文案）、具体类字段不需要 | measured（F081：`sendMessage.input_message_content`、`getThemeParametersJsonString.theme` 两条样例 + 递归校验） | — |
| 嵌套 `@type` 用构造号（数字） | measured（F082：正确号接受、未知号 `Unknown constructor 0x00003039`，新增 `CONSTRUCTOR_IDS` 表） | — |
| `@type` 构造号与函数号取自**构建产物**的 id 表 | measured（F091：源码行 crc32 与规范化 crc32 在 422/3464 个定义上不同；两个生成器改读 `td/generate/auto/.../td_api.h` 后，21 个 action 的随机 id 形态零分歧） | — |
| 具体类字段：`@type` 不校验（可以是任意值或缺失），**但已声明的字段递归校验** | measured（F082 前半 + F084 更正：F082 的三条样本用的都是不存在的字段名 `bg_color`；`folder.name.text:true` → `Expected Object, but receive Boolean`） | — |
| `null` 在任何位置都是「取默认值」，包括 `vector<T>` 的元素自身与 vector 字段 | measured（F086） | — |
| `bool` 字段接受数字与数字字符串（回退 `from_json(int32)`），失败文案仍报原类型 | measured（F085：`include_contacts:"true"` → `Expected Boolean, but receive String`；`include_bots:1` 接受） | — |
| 随机语料（21 个无状态 action 的结构化生成 + 手写语料的字节变异） | measured（F088：12 个种子共 25,496 条零分歧；抓到的 4 类真实分歧——嵌套具体类字段、`null` 元素、`bool` 取数字、`return_none_for_empty_query`——已修，见 F084–F086） | 8 个有状态日志 action 只能按有序序列判 |

## 客户端 lane（首次运行、第二次运行、未授权状态机、真实登录记录）

| 项 | 状态 | blocker / 回流条件 |
|---|---|---|
| 首启序列：`td_create_client_id` → `td_send(setTdlibParameters)` → drain 到 `waitPhoneNumber`（129 行 = 127 `updateOption` + 2 `updateAuthorizationState`） | measured（F076：`tools/client_diff.py`，A/A 地板 + 变异自检 + 两侧逐行相同） | — |
| 遗留 C ABI：`td_json_client_create/send/receive/destroy/execute`（auth lane 143 行 = 现代表去掉 `@client_id` + 1 条畸形请求回包） | measured（F090：`tools/client_diff.py` 的 legacy 段；oracle 内部一致性「遗留 lane == 现代 lane 去掉 `@client_id`」也一并断言） | `destroy` 之后再用句柄是 UB，不测 |
| 异步请求路径（`td_send` 任意函数）：本地可答的（解析失败、同步 action、同步 option）与进 Td 的（未授权 401）分三支，`@extra` 回显在 `@client_id` 之前 | measured（F096, F097：`tools/client_diff.py` 的 async 段，16 条请求逐条相同；`commit_hash` 两侧各自烘焙，按语义比较） | 进 Td 的函数只覆盖未授权态（`waitPhoneNumber`）；登录后的应答不在范围内 |
| 动态值 `unix_time` / `utc_time_offset` / `commit_hash` | measured（F076：语义校验——与实际时刻相差 ≤5 s、两侧时区偏移相同、各自可解释） | `commit_hash` 两侧各自烘焙 HEAD，不做相等比较 |
| `@client_id` 注入（id 从 1 起、每行携带） | measured（F076：两侧 id 都是 1 的断言） | — |
| 同一进程里的第二个 client | unmeasured | 会多 6 条全局 update 且顺序错位（F077）；判据按「一个进程一个 client」设计 |
| 第二次运行（同一 `database_directory`）：127 行 = 125 个 option + 2 状态，值取最终态（首启的 3/5 中间值不再出现） | measured（F078：`tools/client_diff.py` second-run 段，**按集合**比较 + A/A 集合地板 + 变异自检） | 逐行顺序见下一行 |
| 第二次运行的 option 顺序 | unmeasured | oracle 的 run2/3/4 两两不同（首个差异在第 4 行），并发更新顺序不可判；Rust 侧按名字排序输出，判据只比集合 |
| 首个非 `setTdlibParameters` 请求的 6 条全局 update 突发（一次性） | measured（F079：auth 段，`getMe` 与空号码都触发） | — |
| 未授权状态机的响应：空号码、`checkAuthenticationCode`、`checkAuthenticationPassword`、`getMe`、`logOut`→`Closed` | measured（F079：142 行逐行相同 + A/A 地板 + 变异自检） | — |
| 非空号码的 `setAuthenticationPhoneNumber` | unmeasured | oracle 在 0.8 s 内无响应（联网挂起），没有可判输出 |
| 真实登录（`waitCode` → `waitPassword` → `ready`） | unmeasured | oracle 侧形态已记录（F080：六步 222 行），但 Rust 侧没有 MTProto 引擎、不回放登录段，**等价性未测**；回流条件 = 决定实现 MTProto，或接受「只在 oracle 侧留记录」 |
| `setTdlibParameters` 的设备 / 语言 / 版本 / 加密 key（5 个变体） | measured（F083：首启仍 129 行且逐行相同，两次独立运行一致） | — |
| `use_test_dc:false` 的首启 | measured（F080：127 行 = 125 option + 2 状态，随后的登录段另有 60 行） | 登录段本身见「真实登录」行 |

## 存储面（binlog + SQLite KV + TQueue）

| 项 | 状态 | blocker / 回流条件 |
|---|---|---|
| binlog 文件解析（帧头、`format::escaped`、handler 汇总、key trie） | measured（F100–F102：整份输出与 `binlog_dump` 逐行相同；14 个 fixture，10,128–24,576 B，含真实登录生成的库） | — |
| binlog 写侧（从 KV 生成的库） | measured（F185/F186：27 case 里 20 个明文 case 文件逐字节相同；F189/F190：加密 7 case 结构自洽 + 双向交叉读；F191/F192：KV 层 21 case 文件逐字节 + 双向交叉读。原先记 unmeasured 的理由「salt / IV 不可注入」只对**加密**形态成立，而它已由交叉读与结构判据绕开） | 加密形态的**逐字节**仍不可判（IV 随机，两次运行只共享 33 字节前缀），见 F189 |
| `td::SqliteKeyValue`（`set`/`get`/`get_all`/`get_by_prefix`/`get_by_range`/`erase`/`erase_batch`/`erase_by_prefix`/`drop` + `SqliteDb` 的事务计数 + `SqliteStatement` 的 blob 绑定与视图） | measured（F196–F198：12 case + 2 check 例 / 376,832 B，`PASS cases=11 checks=2`，8.3 s；判据 = narration 逐行 + **双向交叉读**（C++ 读 Rust 库、Rust 读 C++ 库）+ FLOOR + abort 对。判据事实：同一批数据经 `getall` 是 **rowid 序**、经 `range`/`prefix` 是 **PK 索引序**（`REPLACE` 把 key 移到 rowid 序末尾）；`get_by_range("", till)` 忽略 `till`；`eraseprefix -` 清空全表；空 `Slice` 绑成 zero-length blob 而非 NULL；`commit` 无 begin 报 `No matching begin for commit` 且嵌套 begin 计两层） | 文件字节（sqlite 3.31 vs 3.53.1）、SQLCipher（`DbKey` 非空）、`explain()`、`trace()`、`last_error` 的 CORRUPT 删库、多元素 `set_all`（单元素已由 `setall` 命令覆盖） 的顺序，逐条理由与回流条件见 F196 |
| `td::TQueue`（`TQueueImpl` 的 `push`/`do_push`/`get`/`forget`/`clear`/`run_gc`/`get_head`/`get_tail`/`get_size` + `TQueueMemoryStorage` 的 log_event_id 分配/`pop`/`replay` + `EventId` 边界与 `operator<<`） | measured（F199–F201：12 case + 2 check 例 / 语料 109 行 / 输出 198 行，`PASS cases=12 checks=2`，7.0 s；判据 = narration 逐行 + FLOOR + abort 对 + `replay` 重建。判据事实：`get_size` **不数 data 为空的末尾槽位**，这条同时决定 `clear(q,0)` 只返回 `size-1` 个、`pop` 对最后一个事件走 rewrite（清 data 留 id）、`get` 返回的是 size 而不是事件数；`max_events=0` 仍会把过期事件从队头 pop 掉；`push` 只在 `tail_id.empty()` 时采纳 hint；错误检查顺序里「太大」先于「已过期」；`EventId::from_int32(0)` 成功且 `empty()`） | `Random::fast` 的初值（语料全程给 hint，无 hint 只判区间）、`run_gc` 的 50 ms 预算与 `& 128` 分片、`Time::now()`、`TQueueBinlog` 的 2314/2315 帧、`close(Promise)` 需要 actor，逐条回流条件见 F199 |
| `td::TQueueBinlog<Binlog>`（`push` 的 `add`/`rewrite`、`pop` 的 `erase`、`pop_batch` 的 `erase_batch`、`replay`；明文与 `--key raw` 加密两代） | measured（F202–F204 + F277–F280：10 case × 2 代 / 10,592 B，`PASS cases=10 bytes=10592`，3.2 s；判据 = 明文段 **binlog 文件逐字节**，加密段 **size = 明文 + 128 字节 `-3` 头** + Python 用文件自身 salt 重算 key_hash + 带 key 的**双向交叉 replay** + 错误 key 对（两侧 `Wrong password`、rc=3）+ 加密侧 FLOOR（不比字节：salt/iv 每代随机）；两段都有 narration 逐行与 FLOOR，selftest 另用**独立的 Python 帧解析**反算 type/flags/size/body。判据事实：`magic = 2314 + (extra != 0)`、帧长 = 32 + body、rewrite **只清 data 不清 extra**（2315 清空后仍 2315）、erase 是 32 字节 `-2/1` 帧且 id 指向被删的 `log_event_id`、`erase_batch` 先 `next_event_id(0)`、**replay 走 processor 的 live 集**（6 帧 → 1 个）、300 字节 payload 用 `0xFE` 长度形式、**加密对队列层透明**（narration 除文件摘要外与明文逐行相同）） | `TQueue::close(Promise)`（要 actor），逐条回流条件见 F202；加密下的 reindex 见 F279；queue 层「明文文件用 key 重开」与孤儿 `.new` 恢复见 F687/F689，queue 层自动 reindex（50 KiB/5 与 100 KiB/4 两级）见 F692/F693 |
| `td::SqliteConnectionSafe` + `td::SqliteKeyValueSafe`（懒打开 / `get` 复用 / `close` / `close_and_destroy` / 删库后 `get` 的致命路径 / 同步 KV） | measured（F217–F219：8 case（6 + 2 abort）/ 65 行语料 / 122 行输出，`PASS cases=8 aborts=2`，1.9 s；判据 = narration 逐行 + FLOOR + 两条 abort（解析致命文案里的 `state N`）+ 10 条手算 cell。判据事实：构造不碰库、`close` 保文件、`destroy` 删文件、`close_state_` 经文案可判（0 / 65537）、kv 在 close 后仍可读） | `SqliteKeyValueAsync`（要串行驱动）、per-thread 连接槽只用到 0 号、真实 sqlite 字节 |
| `td::SqliteKeyValueAsync`（串行驱动：`set`/`get`/`erase`/`erase_by_prefix`/`set_all`/`close`，buffer/flush 与 promise 载荷） | measured（F229–F231：6 case（4 + 2 abort）/ 39 行语料 / 70 行输出，`PASS cases=6 aborts=2`，1.8 s；判据 = narration 逐行 + FLOOR + 两条 abort（空 key）+ 11 条手算 cell。判据事实：promise 在 10 ms 定时 flush 后兑现、`erase_by_prefix`/`set_all`/`close` 强制 flush、close 后只能经 kv-safe 读） | 延迟 flush 的时序本身、多元素 `set_all` 的遍历序、多个 buffered op 的 promise 合批 |
| binlog 写侧的 **reindex**（明文 + 加密，触发线 `(100000,4)` 先命中）与**明文配 key 重开**（regenerate 分支） | measured（F323/F324/F327：3 case / 403,008 B，`PASS cases=30`，2.2 s；明文段文件逐字节 + `summary frames=200 size=66908 leftover=0`、加密段 `size = 128 + 帧和`、`reopen_key` 180 → 204 且 run3 与 run2 逐字节相同。判据事实：reindex 后 replay **不是恒等**——重写过的 id 保留 `flags=1`（199/200 行只差这一字段）；`(50000,5)` / `(300000,3)` / `(500000,2)` 三档在同尺寸重写语料下不可达；**自动 reindex 的 salt 复用**：同一文件 pre 267628 → post 67036（128 + 66908），key_salt 不变、iv 变（F695/F696，`spec4_block` 2 → 3）） | `--keep` + 孤儿 `path.new`（`path` 不存在）时 C++ `init` 会改名；本探针的 Rust 模型仍不改（`tqueue_binlog_probe` 已修，F691）——未判差异，回流条件 = 在本 diff 加 orphan 段 |
| `Binlog::init` 的 `old_db_key` 迁移（`change_key` 路径）：加密→加密、加密→明文、错误 key、同 key 重开 | measured（F330/F331/F334：4 case / 5,224 B，`PASS cases=34`，2.5 s；`migrate_enc` 308 → **204 = 128 + 76**、key_hash 用文件自身 salt 配新 key 重算、双向交叉读；`migrate_plain` **76 B 明文两侧逐字节相同**（`sha256=0f899606…`）；`wrong_key` rc=3 且文件不变；`same_key_reopen` 前后逐字节相同。判据事实：迁移后 replay 按 F327 的规则变 `flags`，错误码是 `Binlog::Error::WrongPassword = -1037284` ⇒ rc=3） | 迁移 case 无第二次 oracle 的 FLOOR（加密不比字节）；「错的 `old_key`」与 `wrong_key` 同臂，未单列 |

## 值类型面（`td/telegram` 的纯值类型）

| 项 | 状态 | blocker / 回流条件 |
|---|---|---|
| `td::Usernames`（构造分类 + `change_editable_username`/`toggle`/`add_secondary`/`delete_secondary`/`deactivate_all`/`reorder_to` + `check_validness` + `can_*` + `operator<<`） | measured（F205–F207 + F211：21 case + 1 check / 146 行语料 / 242 行输出，`PASS cases=21 checks=1`，0.9 s；判据 = narration 逐行 + FLOOR + abort 对 + 8 条手算 cell。两条现状只能靠差分发现：无 editable 时打印仍有前导逗号；`reorder_to` 不复制 disabled 标志 → 整对象作废） | `store`/`parse` 序列化不在范围内；`get_usernames_object()` 的 td_api 对象已由 `td_api_objects` lane 判（F236） |
| `td::MessageId`（三种构造 + 两个有效性区间 + `get_type` 七分支 + `prev/next` 进位 + 调度 date/server 拆解 + `operator<<` 七形态 + 三个向量转换） | measured（F208–F210 + F211：8 case + 4 check / 268 行语料 / 430 行输出，`PASS cases=8 checks=4`，1.1 s；判据 = narration 逐行 + FLOOR + 四条 abort 对 + 10 条手算 cell。判据事实：打印尾巴是低 20 位原值、scheduled 的 next 不跨 server 边界、`get_scheduled_server_message_id` 先 CHECK `is_scheduled_server`） | 两条 order 谓词、storer/parser 不在范围内；`get_message_id(telegram_api::Message*)` 已由 `td_api_objects` lane 判（F236） |
| `td::DialogId`（六个构造 + 五段负区间与 User 正区间 + 四个 CHECK 取值 + 五个 `get_dialog_ids` 重载 + `remove_secret_chat_dialog_ids` + `operator<<`） | measured（F212–F214：7 case + 4 check / 199 行语料 / 302 行输出，`PASS cases=7 checks=4`，0.9 s；判据 = narration 逐行 + FLOOR + 四条 abort 对 + 11 条手算 cell。判据事实：区间端点开闭是核心——`-2×10^12` 不是 secret chat，`-2002147483649` 反而是 Channel；构造器不 CHECK） | `get_message_dialog_id`、`Peer`/`DialogPeer` 构造、storer/parser 不在范围内（需要 TL 对象） |
| `td::GroupCallMessageLimit` + `GroupCallMessageLimits`（JSON 对象 → 七字段、`basic()`、`is_valid`、等级对象、`==`/反向 `<`、等级数组的严格递减/非法丢弃/basic 追加、`get_level`、update 对象） | measured（F426：8 case + 4 check / 77 行语料 / 178 行输出，`PASS cases=8 checks=4`，1.01 s；51 条手算 cell + 3 条派生预测。判据事实：wire 键 `text_length_max`、重复键后者胜、2^51 钳位、`cvttsd2si` 两个 INT 哨兵、颜色 >0xFFFFFF 归 0、非数组 limits 是空 vector 而空数组追加 basic、`get_level` 反向索引） | `unmeasured`：`store`/`parse`；`LOG(ERROR)` 的 stderr 文案 |
| `td::InputDialogId`（构造、`get_input_peer`、`get_input_dialog_ids` 去重/added、`get_dialog_ids`、`get_input_peers`/`get_input_dialog_peers`、`are_equivalent` 的 secret 跳过、`contains`、`remove` 全删） | measured（F427：9 case + 4 check / 77 行语料 / 162 行输出，`PASS cases=9 checks=4`，0.97 s；50 条手算 cell + 3 条派生预测。判据事实：三类 id 的合法区间与空档、chat 不存 hash、先到者胜、secret 在首/中/尾都等价、`remove` 删全部并保序） | `unmeasured`：`store`/`parse`；`LOG(ERROR)` 的 stderr 文案 |
| `td::BusinessGreetingMessage`（wire / td_api 两个构造器、`is_valid`/`is_empty`、`==`、`<<`；`Td` 构建器与 `add_dependencies` 不在范围内） | measured（F436：5 case / 63 行语料 / 108 行输出，`PASS cases=5 checks=0`，0.18 s；5 条 cell + 3 条派生预测。判据事实：wire 的 `days/7*7` 夹到 `[7,28]` 且整除向零截断（0/13→7、20→14、35→28、-8→7、INT32_MIN→7）；td_api 只收 {7,14,21,28}、否则整个对象回默认；`is_valid` = `0 < shortcut <= 1999999999`；recipients 的 user 只滤非法、重复保留） | `unmeasured`：两个 `Td` 构建器、`add_dependencies`、wire nullptr（UB）、`store`/`parse` |
| `td::FactCheck`（静态工厂三短路、`update_from` 四分支、`is_empty`、对象 getter 过滤、4 成员 `==`；`add_dependencies` 与 `store`/`parse` 不在范围内） | measured（F439：6 case / 40 行语料 / 60 行输出，`PASS cases=6 checks=0`，1.5 s；7 条 cell + 3 条派生预测。判据事实：工厂 `is_bot \|\| nullptr \|\| hash==0` → null；`update_from` 唯一复制分支是 `need && !old.need && hash 相等`；`is_empty` 只看 hash；getter 在 `empty \|\| need` 时 null；`==` 4 成员合取且 text 比实体） | `unmeasured`：`add_dependencies`、`store`/`parse`、六类之外的实体、`hash==0 && need`
| `td::BusinessChatLink` + `BusinessChatLinks`（构造器、`is_valid`、两个对象 getter、两个 `operator<<`、列表过滤） | measured（F442：4 case / 28 行语料 / 40 行输出，`PASS cases=4 checks=0`，0.20 s；8 条 cell + 3 条派生预测。判据事实：validity 只看 link 非空；getter 不过滤、类 id `-1902539901`；`<<` 不打印 text；列表丢弃 invalid 项并保序，打印 `{[…], […]}`） | `unmeasured`：wire nullptr（UB）、六类之外的实体、`find_entities` 回退 |
| `td::BotVerification`（构造器、`get_bot_verification` 的 validity 过滤、`is_valid`、`==`、`<<`；对象 getter 要 `Td`，不在范围内） | measured（F445：5 case / 37 行语料 / 56 行输出，`PASS cases=5 checks=0`，0.34 s；7 条 cell + 3 条派生预测。判据事实：两个 id 原样存储不校验；`is_valid` = `0 < bot <= 2^40-1 && icon != 0`（`CustomEmojiId` 无上界，负值 valid）；`<<` 带引号与实体向量） | `unmeasured`：`Td` 对象 getter、`add_dependencies`、`store`/`parse`、六类之外的实体、`find_entities` 回退 |
| `td::ChatTheme`（`emoji` 工厂、`is_default`/`is_gift`、`get_chat_theme_object` 的 Default/Emoji 分支、`==`、`<<`；Gift 分支要吃 `Td` 的 `StarGift`/`ThemeSettings`，不在范围内） | measured（F448：4 case / 25 行语料 / 34 行输出，`PASS cases=4 checks=0`，0.24 s；8 条 cell + 3 条派生预测。判据事实：空串仍是 Default；emoji 字节不校验 UTF-8；对象是 `chatThemeEmoji(name)`（类 id `-1863920197`）；打印无引号） | `unmeasured`：Gift 分支（wire 构造器、`get_gift_chat_theme_object`、`add_dependencies`、`==` 的 star_gift/theme_settings 分量）、`store`/`parse` |
| `td::EmojiGroup` + `EmojiGroupList`（三分支构造器、列表构造器、`is_expired`、`update_next_reload_time`、`get_icon_custom_emoji_ids`；两个 `StickersManager` object getter 不在范围内） | measured（F454：5 case / 23 行语料 / 28 行输出，`PASS cases=5 checks=0`，0.18 s；8 条 cell + 3 条派生预测。判据事实：premium 的 TL 结构没有 emoticons 字段（等价变异）；`next_reload_time = now + 3600` 用 `|delta-3600| < 0.5` 判；默认构造 0.0 ⇒ expired） | `unmeasured`：两个 `StickersManager` getter、`store`/`parse`、`next_reload_time` 的绝对值、`UNREACHABLE` 臂 |
| `td::Dependencies` 的 user 集合 + 四处 `add_dependencies`（`FactCheck`、`BotVerification`、`ChatTheme`、`BusinessRecipients`） | measured（F468：5 case / 27 行语料 / 36 行输出，`PASS cases=5 checks=0`，0.16 s；11 条 cell + 3 条派生预测。判据事实：`add` 只收 `0 < id <= 2^40-1` 并去重；两处 formatter 走查在六类实体下恒空；recipients 是两列表的并集；判据是**排序后**的 id 列表） | `unmeasured`：四个类的 `store`/`parse`（定义在 `.hpp`，要 TL 二进制往返，见 F467）、Gift 分支 |
| `td::BusinessConnectedBot`（wire / td_api 两个构造器、`is_valid`、`==`、`<<`；两个对象构建器需要 `Td`，不在范围内） | measured（F433：5 case + 1 check / 35 行语料 / 52 行输出，`PASS cases=5 checks=1`，0.42 s；5 条 cell + 3 条派生预测。判据事实：bot id 原样存储、`is_valid` 才校验；wire 走 `businessBotRecipients`（user 过滤、重复保留）；td_api 只收 User dialog id 且 `allow_excluded` 硬编码 true；td_api 留空 device/location/date；`<<` 不打印这三个字段而 `==` 比它们） | `unmeasured`：两个对象构建器（要活 `Td`）、`store`/`parse` |
| `td::BusinessBotRights`（wire / td_api 两个构造器、`legacy`、两个对象构建器、`==`、`<<`） | measured（F431：7 case / 74 行语料 / 126 行输出，`PASS cases=7 checks=0`，0.23 s；10 条 cell + 3 条派生预测。判据事实：两侧都按位置复制 14 布尔，index 3 的 wire 名是 `delete_received_messages_`、td_api 名是 `can_delete_all_messages_`；null → 全 false；`legacy` 只置 index 0；wire 对象 `flags_` 恒 0；打印有尾 `]` 而无开括号） | `unmeasured`：`store`/`parse` |
| `td::ForumTopicId` + `td::SavedMessagesTopicId`（纯值部分：`is_valid`/`get`/`==`/`operator<<`、`general()`、与 `MessageId` 往返、`get_unique_id`/`is_author_hidden`、三种打印） | measured（F221–F223：5 case（4 + 1 abort）/ 34 行语料 / 56 行输出，`PASS cases=5 aborts=1`，0.4 s；判据 = narration 逐行 + FLOOR + 一条 abort + 12 条手算 cell。判据事实：topic id 就是 server id、`id==0` 允许而非 server 其它值 abort、隐藏作者常量 `DialogId(2666000)`） | 吃 `Td` 的方法（topic type object / input peer）、`MessageForwardInfo` 构造、storer/parser 不在范围内 |

## 文本变换面（`td/telegram` 的纯字符串函数）

| 项 | 状态 | blocker / 回流条件 |
|---|---|---|
| `get_outline_svg_path`（紧凑编码展开 + `M/L/H/V/C/S/Z` 归一化 + `int` 截断缩放 + `z` 回闭） | measured（F225–F227：6 case / 33 行语料 / 54 行输出，`PASS cases=6`，0.2 s；输出逐字节 + FLOOR + 9 条手算 cell。判据事实：函数自补 `M`/`z`、`z` 仅在偏离起点时补 `L`、`int` 截断、`S` 反射、未知命令空串） | 紧凑编码的 `>=64`/`>=128` 简写不在范围内；`get_outline_object`（td_api 对象）已由 `td_api_objects` lane 判（F236） |
| 生成对象面：`td_api` 的 JSON 打印（`td_api_json_*` 的生成 `to_json`）与三个装配函数 `Usernames::get_usernames_object()`、`get_outline_object(path, zoom, source)`、`MessageId::get_message_id(const telegram_api::Message*, bool)` | measured（F234–F237：5 case + 1 check / 39 行语料 / 100 行输出，`PASS cases=5 checks=1`，0.4 s；判据 = narration 逐行（`json=` 逐字节）+ FLOOR + 非法 UTF-8 的 abort 对 + 13 条手算 cell。判据事实：`int64` 打成 JSON 字符串、`double` 六位小数（`nan`/`inf` 原样）、`bytes` base64、null 的 `object_ptr` 字段整条省略、vector 里的 null 打 `null`、空 vector 打 `[]` | TL `store`（`TlStorerToString`）与其余 ~1100 个生成打印器不在范围内 |
| 媒体几何面：`get_dimensions` / `get_dimensions_pixel_count` / `Dimensions` 的 `==` 与 `<<`；`MediaAreaCoordinates` 的两个构造器、`init` 的夹取与归零、`is_valid`、`get_area_position_object`、`get_input_media_area_coordinates`、`==`/`!=`、`<<` | measured（F239–F242：3 case + 2 check / 32 行语料 / 102 行输出，`PASS cases=3 checks=2`，0.55 s；判据 = narration 逐行（64 位位型 + 六位小数 + `areaPosition` JSON）+ FLOOR + 两条 abort 对 + 14 条手算 cell + 1 条派生预测。判据事实：单边越界整对清零、非有限值先归 0、rotation 夹到 `[-360, 360]` 后负数加 360、TL 构造器丢 `flags` 而 getter 从 `radius > 0` 重算、`==` 是逐字段 `|Δ| < 1e-6` | `store`/`parse` 与 `PhotoSizeSource` 一类几何相邻值类型不在范围内 |
| 静态加密面：`secure_storage::ValueHash` / `calc_value_hash`（`Slice` 与 `DataView` 两条）/ `calc_aes_cbc_state_sha512\|pbkdf2` / `Secret`（校验和、`get_hash`、`clone`）/ `Secret::encrypt`·`EncryptedSecret::decrypt`（两种算法）/ `gen_random_prefix` / `Encryptor`·`Decryptor` / `encrypt_value`·`decrypt_value` | measured（F244–F247：5 case / 60 行语料 / 94 行输出，`PASS cases=5 lines=94`，0.72 s；判据 = narration 逐行 + FLOOR + **双向交叉读** + 篡改后的 `Hash mismatch` + 15 条手算 cell。判据事实：`DataView` 每 128 KiB 一次 `pread`、`AesCbcState` 的 key/iv 切分、`(255 + 239 - sum % 255) % 255` 校验和、`get_hash` 是小端、`to_skip_` 超长时置 0、`finish` 哈希覆盖含前缀的整段明文、`Encryptor` 只接受连续 offset | 随机前缀的**内容**、`create_new` 的随机性、`encrypt_file`/`decrypt_file`（文件路径与 OS 错误）不在范围内 |
| 通知声音面：`NotificationSound` 的 `operator<<` 四形态、`is_notification_sound_default`、`are_equivalent_notification_sounds`、`are_different_equivalent_notification_sounds`、`get_notification_sound_ringtone_id`、`get_legacy_notification_sound`、`get_notification_sound(bool,int64)` 与 TL 对象重载、`get_input_notification_sound`、`dup_notification_sound` | measured（F249–F252：9 case + 2 check / 76 行语料 / 134 行输出，`PASS cases=9 checks=2`，0.72 s；判据 = narration 逐行（原始字节，含 `\0` 与非法 UTF-8）+ FLOOR + 两条 abort 对 + 32 条手算 cell。判据事实：`Local` 即 default、`nullptr` 与 `Local` 的 ringtone id 都是 `-1`、TL 的 `Ringtone(0/-1)` 转 NoSound、`get_input_notification_sound(null,true)` 给 `notificationSoundDefault` | `store`/`parse` 的字节格式在线性上下文里不可达（`G()` LOG_CHECK），只有两条 abort 对；`peerNotifySettings` 的平台分支（`TD_ANDROID`/`TD_DARWIN_*`）按本机构建只判 `other_sound_` |
| 文件来源面：`PhotoSizeSource` 的六个工厂与十个变体 offset、`operator<<`、`get_file_type`、`get_unique`（compare type 折叠 + 12/13 字节 TL 布局）、`unique_less`/`unique_equal`、`get_unique_name`、`operator==`/`!=`、`get_input_peer`、`get_input_sticker_set` | measured（F254–F257：8 case + 4 check / 65 行语料 / 114 行输出，`PASS cases=8 checks=4`，1.26 s；判据 = narration 逐行 + FLOOR + 四条 abort 对 + 20 条手算 cell。判据事实：只有 8/10 个变体可由工厂造出、默认源的 offset 是 -1、thumbnail 的 `'a'`/`'c'` 折叠与 `+5` 位移、type 2 的 unique 是 13 字节（前导 `0x02`）、unique name 的 thumbnail 类型按十进制、`get_input_peer` 的 Chat 分支丢 access hash | `store`/`parse`（本快照里只有声明、没有定义）、`Legacy` 与 `StickerSetThumbnail` 两个不可构造变体、`DialogPhotoLegacy` 的 `get_input_peer` 不在范围内 |
| 搜索过滤面：`MessageSearchFilter` 的 `message_search_filter_count`（20）、`message_search_filter_index`（`f-1`）、`message_search_filter_index_mask`（`1 << index`，`Empty` 为 0）、`call_message_search_filter_index`、`get_input_messages_filter`（17 个合法 + 两个 phone-calls）、`get_message_search_filter`（19 个 `td_api` 类 + `nullptr`）、`operator<<` | measured（F259–F262：6 case + 7 check / 107 行语料 / 202 行输出，`PASS cases=6 checks=7`，1.41 s；判据 = narration 逐行 + FLOOR + 七条 abort 对 + 16 条手算 cell。判据事实：`Size` = 21 所以只有 20 个过滤器、mask 顶到 `1 << 19` = 524288、`Empty` 的 mask 是 0、`Call`/`MissedCall` 只差 `missed` 位、四个 unread 类没有 TL 形式、`td_api` 没有 Call/MissedCall | `get_message_search_filter` 的 `UNREACHABLE` 分支（没有未知 `td_api` 类可造）、`inputMessagesFilterPhoneCalls` 恒为 0 的 `flags_` 不在范围内 |
| 枚举映射面：`TopDialogCategory` 的 `get_top_dialog_category_name`、两个 `get_top_dialog_category`、`get_input_top_peer_category`；`NotificationGroupType` 的 `is_database_notification_group_type` / `is_partial_notification_group_type`、`get_notification_group_type_object`、`get_notification_group_type`、`operator<<` | measured（F264–F267：6 case + 8 check / 54 行语料 / 96 行输出，`PASS cases=6 checks=8`，1.68 s；判据 = narration 逐行 + FLOOR + 八条 abort 对 + 13 条手算 cell。判据事实：`Size` = 10；td_api 的 `topChatCategoryForwardChats`(1695922133) 折进 `ForwardUsers`(6)，`ForwardChats`(7) 只能从 wire 侧 `topPeerCategoryForwardChats` 到达；td_api `nullptr` 是 `Size` 而 wire `nullptr` 是 CHECK；ngt 的 db = Messages/Mentions/SecretChat、partial = Messages/Mentions，越界值 7 在四处 `UNREACHABLE`） | 两个 `get_top_dialog_category` 的未知类 `UNREACHABLE` 分支不可构造（生成类构造函数私有）；`get_notification_group_type_object` 的打印/JSON 归对象面（F236） |
| 照片面（`DialogPhoto` 不碰 `FileManager` 的一半）：`get_profile_photo_id`、`as_fake_dialog_photo`、`dialog_photo_get_file_ids`、`need_update_dialog_photo`、`need_update_profile_photo`、`need_update_dialog_photo_minithumbnail`、两个 `operator<<`、四个 `operator==`/`!=`、`convert_photo_to_profile_photo` | measured（F270–F273：9 case / 53 行语料 / 88 行输出，`PASS cases=9 checks=0`，0.70 s；判据 = narration 逐行 + FLOOR + 18 条手算 cell，**无 abort 对**（这半没有 CHECK/UNREACHABLE 路径）。判据事实：`need_update_dialog_photo` 不比 `minithumbnail` 而 `operator==` 比；`as_fake_dialog_photo` 缺 `'a'`/`'c'` 时塌成空结构；`mneed` 比解码尺寸且取 `max(w,h)`；`convert` 必须同时有 `'a'` 与 `'c'`） | — |
| 照片面（`FileManager*` 那 8 个函数）：`get_profile_photo`、`get_dialog_photo`、`as_dialog_photo`、`as_profile_photo`、`is_same_dialog_photo`、`get_profile_photo_object`、`get_chat_photo_info_object`、`get_chat_photo_object` | unmeasured | **blocked**（F270）：`FileManager` 是 `final : public Actor`（`files/FileManager.h:397`）挡派生，构造器在 `FileManager.cpp:1312` 走 `G()->use_file_database()`、无 `Td` 即 `LOG_CHECK` abort（实测 stderr `[Global.h:916][&context != nullptr && context->get_id() == Global::ID]`），内部 `Context` 虚接口因此无法单独拿来用。回流条件：上游去掉构造器里的 `G()` 依赖或提供可注入接口；`static_assert(std::is_final_v<FileManager>)` 已写进探针，去掉 `final` 会重编失败并触发重判 |
| 枚举映射面（二）：`StickerFormat` 的九个函数（`get_sticker_format` / `by_mime_type` / `by_extension` / `get_sticker_format_object` / mime / 扩展名 / `PhotoFormat` / 两个谓词 / `get_max_sticker_file_size` / `operator<<`） | measured（F302/F303/F306：6 case + 9 check / 66 行语料 / 120 行输出，`PASS cases=6 checks=9`，1.7 s；判据 = narration 逐行 + FLOOR + 九条 abort 对 + 29 条手算 cell。判据事实：扩展名带前导点而 `by_extension` 只收不带点 ⇒ 往返恒 Unknown；`object(Unknown)` 是 `stickerFormatWebp` 不是 nullptr；`Mask` 与 `Regular` 在大小表同值） | `LOG(ERROR)` 的 stderr 文案（含时间戳）与返回对象的序列化不在范围内 |
| 枚举映射面（三）：`UserPrivacySetting` 的四张 14 行映射（`PrivacyKey`→Type、Type→td_api、Type→`InputPrivacyKey`、td_api→Type）+ `get_user_privacy_setting(nullptr)` | measured（F304/F305/F307：5 case + 2 check / 52 行语料 / 86 行输出，`PASS cases=5 checks=2`，0.5 s；判据 = narration 逐行 + FLOOR + 两条 abort 对 + 34 条手算 cell（含 wire≠input 与 14 行恒等的结构断言）。判据事实：td_api 往返 14/14 恒等；wire `privacyKey*` 与 `inputPrivacyKey*` 是两套 id；nullptr 是 `400` + `UserPrivacySetting must be non-empty`） | `Type::Size` 的两条 `UNREACHABLE` 见下 |
| `UserPrivacySetting` 的 `Type::Size` 两条 `UNREACHABLE`（`get_user_privacy_setting_object` / `get_input_privacy_key` 的 `default`） | unmeasured | `type_` 私有且无默认构造，公开 API 造不出 `Size`（F305）。回流条件：上游新增 public 构造或 `operator Type` 让 Size 可达时补两条 `--check` |
| 枚举映射面（四）：`StickerType` 的四函数（`get_sticker_type` 两个重载、`get_sticker_type_object`、`operator<<`） | measured（F318/F319/F321：6 case + 3 check / 29 行语料 / 38 行输出，`PASS cases=6 checks=3`，0.67 s；21 条手算 cell。判据事实：`(is_mask, is_custom_emoji)` 里 custom 先判 ⇒ `(1,1) = CustomEmoji`；td_api `nullptr` → `Regular`；类 id `56345973` / `-1765394796` / `-120752249`；打印 `Regular`/`Mask`/`CustomEmoji`） | abort 的 stderr 文案不进判据 |
| 枚举映射面（五）：`ConnectionState` 的 `get_update_connection_state_object`（内含 file-static 的六分支） | measured（F332/F333/F335：3 case + 2 check / 20 行语料 / 26 行输出，`PASS cases=3 checks=2`，0.39 s；15 条 cell。判据事实：五态类 id `1695405912 / -93187239 / -1298400670 / -188104009 / 48608492`、`update` id 恒 `1469292078`；`Empty=5` 走 UNREACHABLE、越界 6 走 LOG(FATAL)，两侧同 abort） | abort 的 stderr 文案不进判据 |
| 颜色面：`PeerColor` 的五条构造路径（null / `peerColorCollectible` / 掩码缺失 / color 无效 / emoji 非零） | measured（F337/F338/F341：7 case / 34 行语料 / 46 行输出，`PASS cases=7 checks=0`，0.20 s；26 条 cell。判据事实：`peerColor::COLOR_MASK = 1`（不是 134217728）、`BACKGROUND_EMOJI_ID_MASK = 2` 但构造器**从不检查**它；`AccentColorId::is_valid` 只有下界（`7`/`INT32_MAX` 有效、`-1` 归零）、`CustomEmojiId::is_valid` 只判非零（`-1`/`INT64_MIN` 保留）） | `LOG(ERROR)` 的 stderr 文案（含 TL dump）不进判据 |
| 验证状态面：`get_verification_status_object` | measured（F339/F340/F342：6 case / 53 行语料 / 86 行输出，`PASS cases=6 checks=0 selftest=15`，0.17 s。判据事实：null 臂只有 `(false,false,false,0)`；`emoji=-1`/`INT64_MIN`/`INT64_MAX` 原样进 `custom_emoji_id`；`Td*` 参数未使用（传 nullptr）） | — |
| 群通话 id 面：`InputGroupCallId` 的值语义与对象构造器 | measured（F344/F345/F348：5 case + 1 check / 26 行语料 / 32 行输出，`PASS cases=5 checks=1`，0.29 s；18 条 cell。判据事实：`==` 只比 `group_call_id_` 而 `is_identical` 比两字段；`is_valid` 只判 id 非零；`get_hash` 只吃 id；打印 `input group call <id>` 不含 access_hash；错类对象（`inputGroupCallSlug`）经 LOG 后两字段留零；`nullptr` 是 CHECK abort） | `Hash<int64>` 本体与 `store`/`parse`（要 `Td`）不在范围内 |
| 邮件验证码面：`SentEmailCode` | measured（F346/F347/F349：7 case / 44 行语料 / 66 行输出，`PASS cases=7 checks=0`，0.19 s；24 条 cell。判据事实：长度窗口 `[0,100)`（`-1/100/INT32_MAX` → 0）；`is_empty` 只看 pattern；字段逐字节透传；类 id `1151066659`；`len=` 用公开 `store` 模板读回） | 无 abort 对（函数无 CHECK）；TL parser 的字符串净化故意不经过 |
| 服务条款面：`TermsOfService` | measured（F351/F352/F355：7 case / 38 行语料 / 54 行输出，`PASS cases=7 checks=0`，0.21 s；25 条 cell。判据事实：`id` 是 `dataJSON.data_` 原始字节；**六条「文本为空」路径都清 id**（空格、`\n  \n`、`U+2000`、`U+200B`、`U+00A0`、非法 UTF-8），`empty=` 区分「本来空」与「被清」；`min_age` **不看 `MIN_AGE_CONFIRM_MASK`**；文本终态 NUL→空格、`\r`/`U+2028` 被删；对象上 `entities` 恒为 0） | `fix_formatted_text` 的 35000 字节上限属那条 lane；非空 entity 向量本语法造不出 |
| 通行密钥面：`Passkey` | measured（F353/F354/F356：5 case / 29 行语料 / 40 行输出，`PASS cases=5 checks=0`，0.15 s；23 条 cell。判据事实：构造器守卫 `!is_valid() && != CustomEmojiId()` 是恒假死代码（`A && !A`），五个 emoji 边界全原样；五字段逐字复制、日期不校验；类 id `-1200601505`） | 守卫体的 LOG 分支不可达（只有变异能触发）；`CustomEmojiId` 本体不在范围内 |
| 入会参数面：`GroupCallJoinParameters::get_group_call_join_parameters` | measured（F358/F359/F362：10 case / 54 行语料 / 80 行输出，`PASS cases=10 checks=0`，0.27 s；23 条 cell。判据事实：UTF-8 检查在空判**之前**；`allow=1` 时 nullptr / 空 payload / `audio=0` 三态都成功且全零、输出逐字相同；`audio_source_id == 0` 单独触发空判；清洗 `\r` 删、NUL→空格、U+200E→U+200C；两条 400 文案逐字） | `clean_input_string` 本体（已判）不重判；35000 字节上限不触发 |
| 管理员面：`DialogAdministrator`（构造器 + `operator<<`） | measured（F360/F361/F363：5 case + 1 check / 29 行语料 / 40 行输出，`PASS cases=5 checks=1`，0.29 s；20 条 cell。判据事实：`Creator` → `creator=1` 且 `edited` 恒 0、强制管理员构造器 → `creator=0`；打印 `ChatAdministrator[user <id>, title = <rank>, is_owner = <true|false>, can_be_edited = <true|false>]` 逐字；`CHECK(is_administrator())` 是 abort 对） | **`blocked`**：`get_chat_administrator_object` 要活 `UserManager`；**`unmeasured`**：`UserId` 非法值不会让构造器 abort（实测 `0` 与 `MAX+1` 都 exit 0） |
| 待办完成面：`ToDoCompletion`（构造器 / `is_valid` / `==` / `add_dependencies`） | measured（F365/F366/F369：6 case + 1 check / 28 行语料 / 34 行输出，`PASS cases=6 checks=1`，0.36 s；20 条 cell。判据事实：`is_valid` 严格 `date > 0`；`==` 三字段、`!=` 为否定；依赖面 chat→`ids=-7`、channel→`ids=-1000000000005`、User→`n=0`；`CHECK(nullptr)` 是 abort 对） | **`unmeasured`**：User 分支加的是私有 `user_ids`，无公开 getter（仪器每次打印 `unmeasured deps user`） |
| 钱包证明面：`TonWalletOwnershipProof::get_ton_wallet_ownership_proof` | measured（F367/F368/F370：6 case / 35 行语料 / 50 行输出，`PASS cases=6 checks=0`，0.16 s；22 条 cell。判据事实：分支顺序 null → 公钥 → 签名；长度严格 32/64（交叉 12 行只有 `(32,64)` 成功）；三条 400 文案逐字；`timestamp` 原样、签名 64 字节深拷贝） | 无（`BufferSlice`/`Ed25519` 本体不在范围内） |
| AI 语气示例面：`AiComposeToneExample` | measured（F372/F373/F376：11 case / 85 行语料 / 140 行输出，`PASS cases=11 checks=0`，0.54 s；25 条 cell + 40k 行随机语料。判据事实：`is_empty` 是两段 AND；与 ToS 同一条文本管线；实体可塞且 `==` 区分同文本；实体管线（嵌套拆分 / 相邻合并 / 越界丢弃 / surrogate 断开）；35000 字节上限） | `unmeasured`：`find_entities` 的八类识别器未转写（仪器每次打印） |
| 礼物背景面：`StarGiftBackground` | measured（F374/F375/F377：9 case / 28 行语料 / 30 行输出，`PASS cases=9 checks=0`，0.25 s；18 条 cell。判据事实：三色原样透传且不 clamp（`-1`/`INT32_MIN/MAX`/`0xFFFFFF`/`0x1000000` 全保留）、十进制打印、`==` 三字段） | `unmeasured`：默认构造与 `store/parse` 不在本语法 |
| 排序枚举面：`ReferralProgramSortOrder` | measured（F380/F381/F383：3 case + 2 check / 13 行语料 / 12 行输出，`PASS cases=3 checks=2`，0.46 s；11 条 cell。判据事实：`Profitability=0`/`Date=1`/`Revenue=2` 单射；`nullptr` 与 Profitability 同值；类 id `-1963282585`/`-1558628083`/`1923269304`；伪造对象经 `--check forge` 与脚本 `rsoforge` 两条路 abort） | abort 的 stderr 文案不进判据 |
| 随机语料模式（`ai_compose_tone_example --fuzz`） | measured（F379/F382：`--fuzz --seeds 1,2,3 --rows 2000` → `mismatches=0`，1.2 s；默认 7 seed × 4000 = 28,000 行 1.7 s。自检：A/A 输出 md5 相同、阳性对照（`pos += 1` 重注 round 88 bug）立刻红、`--selftest` 与门禁项数不变。每 seed 覆盖 `ace` 724–779 / `null` 332–361 / `cmp` 889–918，错误路由含非法 UTF-8 / 负 offset / 越界 / 负数长度 / surrogate 中间起终，「`U+2028` 被删且实体存活」每 seed 9–16 行） | `unmeasured`：回退扫描的八类识别器仍未转写（生成器用字符集保证不出现可识别模式） |
| 标记语料模式（`parse_text_entities --fuzz`） | measured（F385/F387/F388：`--fuzz --seeds 1,2,3 --rows 2000` → 6000 case、`mismatches=0`、1.4 s；`--selftest` 固定 150 行 → `PASS cases=150 roundtrip=29 skipped=29`，10 条手算 cell，另有一条比较器灵敏度自检。语料含 v2 链接（含空 url / 空 text / `\]` 转义）、三条坏 href、`tg-emoji` 的 0/负数/非法 id、`tg-time` 的坏格式与负 unix、围栏块与反斜杠转义。六个入口的成功率（seed 1）：html 405/780、md2 185/303、md1 193/212、md0 94/105、md3 292/292、writer 208/308。往返恒等是**推导出来的类**：要求「文本不被 writer 归一化」**且**「文本不是活语法」（两条都由探针反算，F392）**且**「实体两两不重叠」，其余计 skipped（seed 1 = 168）。| `unmeasured`：错误回退里的八类 `find_entities` 识别器未转写；`textParseModeMarkdown` 的版本 3 起未生成 |
| 列表类型枚举面：`ReactionListType` / `StickerListType` / `EmojiGroupType` | measured（F386：7 case + 5 check / 31 行语料 / 48 行输出，`PASS cases=7 checks=5`，1.4 s；9 条 cell。判据事实：三个 `MAX_*` 是数组长度 3/4/4 而不是最大序号；`EmojiGroupType::ProfilePhoto` 打印成 `"ChatPhoto"`；`nullptr` 类目是 `Default`；五个 `default` 分支越界必 abort） | **`unmeasured`**：`get_emoji_group_type` 的 `UNREACHABLE` 臂要一个四类之外的生成类 id，构造不出来 |
| 金额与自毁时间面：`TonAmount` / `MessageTtl` | measured（F391：6 case / 59 行语料 / 106 行输出，`PASS cases=6 checks=0`，0.30 s；12 条 cell。判据事实：`get_ton_count` 的界是 `1<<51` 的**闭区间**（`max` 原样、`max+1` 钳），`allow=0` 时任何负值归 0，`allow=1` 时下界钳到 `-max`；`MessageTtl` 的负值在构造器里清零，所以 `get_input_ttl_period` 也读 0，`ttleq=-1,0 eq=1`） | `unmeasured`：两个类的 `store`/`parse` 是模板，只能经 `TdDb` 走 |
| 论坛话题图标面：`ForumTopicIcon` | measured（F399：3 case / 23 行语料 / 40 行输出，`PASS cases=3 checks=0`，0.18 s；8 条 cell。判据事实：构造器 `& 0xFFFFFF` 掩码（`-1` → 16777215、`0x1000000` → 0）、`edit_custom_emoji_id` 幂等（`step0=1 step1=0 step2=0`）、打印按「非 0」追加 emoji 且不掩码、对象类 id -818765421） | `unmeasured`：`store`/`parse` 是 log-event 模板，只经 `Td` 走；默认构造器的 `0x6FB9F0` 未被任何命令覆盖 |
| 活动故事状态面：`ActiveStoryState` | measured（F403：2 case / 24 行语料 / 44 行输出，`PASS cases=2 checks=0`，0.11–0.28 s；9 条 cell。判据事实：非服务器 id（`0`/`-1`/`2000000000`/`INT32_MAX`）一律 `nullptr`（live 也是）；live 压过 unread 且带 active id；`==` 只在 live 时比 id，非 live 只比「有没有未读」，所以 `(5,3)` 与 `(6,3)` 相等） | `unmeasured`：`has_unread_stories()` 里对 live 的 `CHECK` 经公开 API 不可达；`StoryId` 的值面另属自己那条 lane |
| Web App 打开参数面：`WebAppOpenParameters` | measured（F406/F415：**9 case / 92 行语料 / 166 行输出**，`PASS cases=9 checks=0`，0.33 s；25 条 cell。判据事实：`FullSize` 两个 flag 都置 0；`clean_input_string` 把 `0..=9`/`11..=32` 变空格、保留 `\n`、删 `\r`，非 UTF-8 **整串清空**，`7f` 保留；截断落点由**首字节的输出偏移**决定而不是输入长度——ASCII 恒 34996，2/3/4 字节字符跨界时落 34997/34998/34999，可达区间 34996–35000；串尾 `U+2028` 与 `U+0333/U+033F/U+030A` 只要整串在末尾就被删，而 `pos + 2 < str_size` 的 `<=` 方向在合法 UTF-8 下**不可达**（`check_utf8` 先拒未终止序列）；32 字节控制符矩阵清洗后剩 31 字节） | `unmeasured`：`replace_offending_characters`（截断之后运行，需要相邻两个 `U+200E/U+200F`；`payload_line` 断言语料不含，结构上不可达）；`get_input_theme_parameters` 走 `ThemeManager` |
| 禁止礼物设置面：`DisallowedGiftsSettings` | measured（F409/F410：4 case / 52 行语料 / 96 行输出，`PASS cases=4 checks=0`，0.48 s；8 条 cell。判据事实：`acceptedGiftTypes` 构造器逐位取反、wire 构造器原样复制；`get_accepted_gift_types_object` 的传参序与打印序里 `from_channels`/`premium` **相反**；`plain` 全允许 = `input=null`） | `unmeasured`：`store`/`parse` 是模板，只经 `Td` 走 |
| AI 语气面：`AiComposeTone`（纯面）+ `AiComposeTones`（空容器） | measured（F416：**9 case / 70 行语料 / 122 行输出**，`PASS cases=9 checks=1`，0.73 s；21 条 cell，3 种子 × 2000 行随机语料 `mismatches=0`；1 个 abort 对（`nullptr` → `CHECK`，两侧 rc `3221226505`）。判据事实：`operator==` 首项就是 `type_`；`UserId::is_valid()` = `0 < id <= 2^40-1`（`2^31` 合法保留）、`CustomEmojiId::is_valid()` 只判 `id != 0`（构造器里那条 clamp 是**死代码**）；Custom 的 input 只发 `id/access_hash`（slug/title/prompt/installs 全丢，空 slug 也发 ID）、Default 只发 `slug`；`has_name` 只比 `slug_`、`has_id` 只在 Custom 为真；空容器名字规则 = 空→`nullptr`、全 `[A-Za-z0-9_-]`→slug、否则 400 `Style not found`） | `unmeasured`：需活 `Td` 的三处（`get_text_composition_style_object`、`AiComposeTones(Td *, …)`、`get_update_text_composition_styles_object`，无 `Td` 会在 `LOG_CHECK` 处 abort）；`add_dependencies`（`Dependencies::user_ids` 无公开访问器）；`store`/`parse`（模板无定义）；`english_example_` 的深管线归 `ai_compose_tone_example` lane |
| 文本实体识别模式（`get_text_entities --fuzz`） | measured（F395：`--selftest` 固定 150 行`PASS cases=150 plain=31+0 mixed=83+49 boundary=36+28`，10 条手算 cell；`--fuzz --seeds 1,2,3 --rows 2000` → 6000 case、`mismatches=0`。六类入口 = 无触发字符 / 十二个识别器随机拼接 / 识别器与 astral 与组合符紧贴 / 两两组合 × 四种分隔符 / 三段组合 × 随机分隔符 / 字符级随机串；语料含 TLD/host 形态、六个 `tg://`、cashtag 近失、**两个触发字符紧贴**、电话形状（无 phone 实体）与时间戳边界。阳性对照三条全红（mention 门槛、词边界守卫、`media_timestamp` 计算），另有一条是**把本轮修掉的 `$` 尾随守卫撤掉**（F400） | `unmeasured`：只经 `get_formatted_text` 错误回退到达的八类扫描（与 F372 同一缺口） |
| 生日面：`Birthdate`（9 个纯定义） | measured（F419：**6 case / 64 行语料 / 116 行输出**，`PASS cases=6 checks=37`，0.04 s；37 条 cell + 3 种子 × 2000 行随机语料 `mismatches=0`。判据事实：`init` 先夹年（∉[1800,3000] → 0）**再**校验日/月，`days_in_month(0,2)` 因 `is_leap(0)` 为真 ⇒ `(29,2,1500)` 被接受成 `29.2.0`；打包 `day \| month<<5 \| year<<9`，边界含等号；`get_input_birthday` 的 `YEAR_MASK` 由读回的年重算；`api` 构造器完全不看 `flags`） | `unmeasured`：`store`/`parse`（模板，只经 `Td` 走）；`days_in_month` 的 `month = 0` 越界读不可达（`init` 的短路在它前面） |
| JSON 值访问器面：`get_json_value_bool/int/long/double/string` | measured（F420：**6 case / 52 行语料 / 46 行输出**，`PASS cases=6 checks=5`，0.95 s；31 条 cell + 5 个 abort 对（`nullptr` → `CHECK`，两侧 rc `3221226505`）。判据事实：`_int` 是截断（1.9→1、−2.5→−2）；`_long` **也吃 string**（`to_integer<int64>` 的数字前缀 + unsigned 回绕：`"12abc"→12`、`" 12"→0`、`"+12"→0`、22 个 9→1864712049423024127、`"9223372036854775808"→INT64_MIN`）；类型不命中回落 0/false/0.0/空串且只写 stderr） | `unmeasured`：越界 double → int 是 C++ **UB**（本构建落到 `cvttsd2si` 哨兵，只钉这个构建）；`sv=-` / `bv=0` 两个格式固有盲点（分不清空串与非字符串、`false` 与非 bool）。解析与转换见下面两行（round 100 已立） |
| JSON 解析/编码面：`get_json_value` / `get_input_json_value` / `get_json_string` | measured（F423：**9 case / 107 行语料 / 107 行输出**，`PASS cases=9 checks=0`，0.03 s；58 条 cell + 3 种子 × 2000 行随机语料 `mismatches=0`。判据事实：数字**编码**走 `FixedDouble(x, 6)`（`0.1`→`0.100000`、`3.14159265358979`→`3.141593`、`1e-320`→`0.000000`）；`1e400` 被 `num_get` 钳到 `±DBL_MAX` 而不是 inf；`to_double` 是流语义（`1e`→0、`1.2.3`→1.2、`1-2`→1.0）；深度 **102** 层才拒（`DEFAULT_MAX_DEPTH = 100` 按容器递减）；重复键与键序保留；编码侧非法 UTF-8 的对象键丢 member、字符串值变 `""`） | `unmeasured`：`LOG(ERROR)` 的 stderr 文案；`round` 的第二次解析失败分支从文本不可达；`clean_input_string` 的 35000 截断（在 F424 那行判了） |
| JSON 转换面：`convert_json_value_object`（wire→td_api）/ `convert_json_value`（td_api→wire） | measured（F424：**10 case / 92 行语料 / 82 行输出**，`PASS cases=10 checks=4`，0.84 s；45 条 cell + 4 个 abort 对 + 3 种子随机语料。判据事实：td_api→wire 对键与字符串值都跑 `clean_input_string`（非法 UTF-8 → 整串清空、控制符→空格、`\r` 删、`U+2028..202E` 与 `U+0333/033F/034A` 删、截断停在字符结束处 ≥ 34997）；`U+200E/200F` 存活该函数后由 `replace_offending_characters` 改成 `U+200C`（该函数在这条面上**可达**）；wire→td_api 不清洗；`convert_json_value(nullptr)` → `jsonNull` 不 abort） | `unmeasured`：`store`/`parse`（模板只经 `Td`）；stderr 文案 |
| 商务收件人面：`BusinessRecipients`（纯面） | measured（F421：**6 case / 56 行语料 / 100 行输出**，`PASS cases=6 checks=26`，0.04 s；26 条 cell + 3 种子随机语料 `mismatches=0`。判据事实：`UserId::get_user_ids(..., true)` 只滤非法值、**不去重、保序**；td 构造器只收 `DialogType::User`；excluded 在 `allow_excluded && exclude_selected_` 时**尾插**并清空；`==` 读 excluded 而 `<<` 不打印它；`<<` 的子句自带逗号前后空格与尾空格） | `unmeasured`：`get_business_recipients_object` / `get_input_business_recipients` / `get_input_business_bot_recipients`（都要活 `Td`，无 `Td` 在 `LOG_CHECK` abort）；`add_dependencies`（`Dependencies::user_ids` 无公开访问器）；`store`/`parse` |

## 日期格式化面（`td::FormattedDate` 的 flags 位掩码）

| 面 | 状态 | 判据 / 剩余缺口 |
|---|---|---|
| `td::FormattedDate`（两条 `get_formatted_date`、七 bool 构造器、`get_date_time_formatting_type_object`、`get_input_message_entity_formatted_date`、`get_input_text_date`、`==`/打印） | measured（F282–F285：7 case / 语料 101 行 / 输出 188 行，`PASS cases=7 lines=188`，0.30 s；判据 = narration 逐行 + FLOOR + 22 条手算 cell，**无 abort 对**。判据事实：`"dD"`/`"Dd"` 都是 24 而构造器只给 8、只有 td_api 重载拒绝 `date<=0`、`"rt"` 非法、空串合法、`typeobj 33` 是 `rel`、`typeobj 0` 是 nullptr） | `store`/`parse`（两个 int32，无独立语义）与 `get_formatted_date(date,type_ptr)` 的 `UNREACHABLE` 分支（两个子类，构造不出第三个） |

## 反应面（`td::ReactionType` 的四种编码）

| 面 | 状态 | 判据 / 剩余缺口 |
|---|---|---|
| `td::ReactionType`（两种解码 + 三条构造、三层出口、`get_hash`、`get_reaction_types_hash`、`<` 全序、`==`、打印） | measured（F287–F290 + F298–F300：10 case + 3 check / 语料 88 行 / 输出 156 行，`PASS cases=10 checks=3 lines=156`，1.2 s；判据 = narration 逐行 + FLOOR + **一组 abort 对**（`#zz` 撞 base64 CHECK、`#abc` 撞 8 字节 CHECK、正常 custom 必须 0）+ 17 条手算 cell + **8 条 `hashlib` 反算 cell**（`emoji_hash` 那八行不走「抄 oracle」）。判据事实：`""`/emoji/`#`+base64(LE i64)/`$` 四态、`$ < "" < "#…" < emoji` 的非字典序、空串两个 td_api 出口是 nullptr、`#`/`$` 防伪 + `check_utf8`、`hash(👍+VS16) == hash(👍)` 而 Fitzpatrick 与 ZWJ 各自独立） | 无（F288 的 emoji 分支已由 F298–F300 关闭） |

## emoji 面（`tdutils` 的 emoji 表与规则）

| 面 | 状态 | 判据 / 剩余缺口 |
|---|---|---|
| `td::is_emoji` / `find_emojis` / `get_fitzpatrick_modifier` / `remove_fitzpatrick_modifier` / `remove_emoji_modifiers` / `remove_emoji_selectors` | measured（F292–F296：5 case / 语料 2434 行（2370 项全表 + 64 边界）/ 输出 4858 行，`PASS cases=5 lines=4858`，0.3 s；判据 = **判定**（`is_emoji` 布尔）+ **结构**（`find_emojis` 的 slice 列表）+ **逐字节**（四个变换）+ FLOOR + 19 条手算 cell。判据事实：表项无 ZWJ 且「基础 + 末尾 VS16」也不在表里，`is_emoji` = 剥一个末尾 VS16 + 按 `U+200D` 拆分逐段判；`is_emoji` 只在前 32 字节找第一个 `0xE2`；`remove_emoji_modifiers(.., false)` 保留 VS16） | `is_emoji_element` 的「两个连续 VS16 拒绝」在当前表下等价（F296）；`remove_emoji_selectors` 结尾的 `CHECK(is_emoji(str))` 不可达 |

## 杂项纯函数面（`td/telegram/misc.cpp`）

| 项 | 状态 | blocker / 回流条件 |
|---|---|---|
| `get_emoji_fingerprint` / `get_emoji_fingerprints`（333 项表的 `& 0x7FFF…` 掩码与取模、32 字节按 4 个大端 `uint64` 解包） | measured（F309/F310/F313：4 case / 361 行语料 / 738 行输出，`PASS cases=4 checks=0`，0.16 s；361 条 cell，其中 **333 行由 Python 独立解码 `misc.cpp` 的 `u8""` 转义反算**，不抄 oracle。判据事实：表长 333、`333→0`、`666→0`、`1000→1`、符号位被掩掉、`0xFFFF…` 落 79、`fps` 全 FF 也落 79） | 短于/长于 32 字节的 buffer（函数不校验长度，UB，无 oracle 答案）；`get_emoji_fingerprint` 单数在 `misc.h` 无声明（探针手工重声明后链 `libtdcore.a` 的非 static 定义） |
| `misc.cpp` 剩余七个小纯函数（`check_currency_amount` / `validate_bot_language_code` / `is_valid_color` / `get_premium_duration_month_count` / `get_premium_duration_day_count` / `find_authentication_codes` / `is_empty_string`） | measured（F311/F312/F314：7 case / 138 行语料 / 262 行输出，`PASS cases=7 checks=0`，0.20 s；46 条手算 cell。判据事实：`MAX_AMOUNT` 是 12 个 9、premium 双向不对称（`prem 0 → 7`、`premd 0 → 1`）、越界都回 7 天、auth code 按数字个数 5..7（`12345-67890` 是 10 位 → 不收）、`is_empty_string` 视 `\0`/ZWSP/RTLO/BOM 为空格且截断 UTF-8 非空） | `strip_rtlo=true`（`is_empty_string` 不可达）、`utf8_truncate` 的截断分支（`max_length` 恒等于原长，不可观察）、`search_strings_by_prefix`（`Hints` 的薄包装，回流条件 = `Hints` 抽成共享 Rust 模块） |
| `misc.cpp::search_strings_by_prefix`（`Hints` 的薄包装：`total_count` 与索引序列） | measured（F316/F317/F320：9 case / 155 行语料 / 292 行输出，`PASS cases=9 checks=0`，0.30 s，36 条 cell；前置重构 `rust/src/telegram_hints.rs` 完成，`hints_diff.py` 回归**逐字不变**。判据事实：`total_count` 是**限流前**的匹配数；`limit<0` → 空表 + 满 total；空 query `all=1` → `0..N-1` 升序、`all=0` → `total=0`；空串项登记成 `" "`，只计入总数不匹配任何非空 query） | `narrow_cast<int32>` 的截断本身（需 ≥2³¹ 条，语料不可达） |

## 协议面与 RPC 面

| 项 | 状态 | 判据形态 |
|---|---|---|
| auth_key 交换步骤 1–9（resPQ、pq 分解、p_q_inner_data、server_DH、g_b/auth_key/KDF） | measured（F103–F106：官方向量 14 字段） | 逐字节 |
| 消息加密（msg_key、KDF2、AES-256-IGE） | measured（F107：4 字段） | 逐字节 |
| 完整包（salt/session_id/msg_id/seq_no/length/padding） | measured（F108：6 字段，TDLib 写 → Rust 读） | 字段（padding 随机） |
| intermediate framing | measured（F109：3 case；padded 只比 magic） | 逐字节 / 字段 |
| seq_no 状态机 | measured（F110：6 值逐值相同） | 逐字节 |
| msg_id 生成 | measured（F110：三条不变式） | 不变式（`Random::secure_int32`） |
| RPC 请求头（invokeWithLayer + initConnection） | measured（F111：96 B） | 逐字节 |
| `rpc_error` 编解码 | measured（F112：24 B 字段，双向 roundtrip） | 逐字节 |
| AuthData 的 salt 状态机（`set_server_salt` / `set_future_salts` / `update_salt` / `is_server_salt_valid` / `has_salt` / `need_future_salts`） | measured（F113：与时间差、窗口一起 3,026 步；边界 `valid_until == server_time + 60`、`valid_since == server_time` 都覆盖） | 逐字节（注入 `now`，双精度按位型） |
| 服务端时间差（`update_server_time_difference` 的 `cur + 1e-4` 迟滞、`reset`）与入站/出站 msg_id 窗口 | measured（F113：`(st−150, st+30)` / `(st−300, st+30)` 四侧边界） | 逐字节 |
| `check_packet`：session 校验、奇偶、1000 槽 duplicate checker（插入、2N 压缩、duplicate、very old） | measured（F113：含 2,001 条 id 的压缩段与三种错误文案） | 逐字节 |
| `check_packet` 的 `Ignore too old or too new` 分支 | unmeasured | 时间差被 update 改成 msg_id 高 32 位后该判据恒真，脚本构造不到；回流条件 = 找到能让 update 返回 true 且窗口不成立的输入（或改成可注入的比较器） |
| 维护类服务消息编解码（`bad_msg_notification` / `bad_server_salt` / `new_session_created` / `pong` / `msg_resend_req` / `msg_detailed_info` / `msg_new_detailed_info`） | measured（F114：41 case / 344 字段字节，含抽象分派双向 roundtrip 与三种解析错误文案） | 逐字节 |
| MTProxy secret（`ProxySecret`：`from_link` 三级回退、`from_binary` 长度与 truncate、`get_encoded_secret`、`get_proxy_secret`、padding / TLS 判定、domain） | measured（F116：128 case，41 手写 + 87 随机；三类错误文案与拒绝原因） | 逐字节 |
| `MtprotoHeader` 选项矩阵（代理类型 × emulator × 语言包/语言码 × tz_offset × 非 ASCII/长字符串；default 与 anonymous 两份头） | measured（F118：85 case，含 flags 三位、代理块与 Web 固定 443、`X` 自定义语言码、TL 长字符串 253/254/300；F119 记录 argv 编码的仪器坑） | 逐字节 |
| `rpc_result` / `msg_container` 解析、`req_msg_id` 匹配 | measured（F124：容器与单包、`rpc_error`、`req_msg_id == 0` 的拒绝、默认对象透传的 `original/size` 都逐字节相同；`msgs_ack` / `new_session_created` / detailed-info 族 / `msgs_all_info` / `msgs_state_info` 也已对齐；gzip_packed 两层、`pong`、`future_salts` 已在 F130 补齐） | 逐字节 |
| `bad_msg_notification` 的 `error_code`→动作表与 `bad_server_salt` 的换盐策略 | measured（F124：11 个 code 加 48 换盐，文案与关闭时机全等；F125 变异证明逐条在判据里） | 逐字节 |
| Web 代理纯函数（`get_web_proxy_secret` / `get_web_proxy_link_secret` / address / 标记 link secret / HMAC bridge capability） | measured（F126：26 case，含 0x70 标记的三种底层 secret、path 有无的分支、非 ASCII server；F127 变异证明上下文常量在判据里） | 逐字节（未覆盖 host 归一化的 IDN 分支） |
| `misc.cpp` 轻量清洗与用户名判定（`clean_username` / `clean_phone_number` / `replace_offending_characters` / `is_valid_username` / `is_allowed_username`） | measured（F128：44 case，含 trim 六个字符、非 ASCII、连续段与截断序列、32/33 字节边界、保留前缀表；F129 两次变异证明小写映射与前缀表都在判据里；F134 把 lane 扩到 80 case） | 逐字节 |
| `clean_name` / `strip_empty_characters` / `clean_input_string` | measured（F134/F135：74 条 argv + 6 条 stdin，含 34996/34997/35000 字节边界、19 个空格字符与 `U+F0000..U+F00FF` 块、Höhrmann UTF-8 检查；F135 三次变异证明 NBSP 折叠、长度上限与空格表首字节集都在判据里） | 逐字节 |
| `DhHandshake::check_config` 的四段判定（2048-bit 位数、`p mod 4g` 二次剩余表、`p` 素性、`(p-1)/2` 素性；`DhCallback` 为 `nullptr` 时跳过缓存分支） | measured（F136：32 case，含 RFC 3526 group 14 与一个 `p` 素数但 `(p-1)/2` 合数的 2048-bit 例；F137 三次变异分别打中模表、半素数检查、位数检查） | 判定（分支枚举 + 随机模数；素性结论与 OpenSSL 对齐） |
| `RSA` 的 PEM 解析（SPKI 与 PKCS#1、base64 + DER）、三种失败文案、`get_fingerprint`、裸 `x^e mod n` 的 encrypt / decrypt_signature | measured（F138–F140：23 case，PEM 由仪器现场构造；坏 base64 / 空文件 / 非 SPKI / EC key / 2040-bit / `x >= n` 都覆盖） | 逐字节 |
| `PublicRsaKeySharedMain` 的 main/test key 表（PKCS#1 PEM 常量、`{...}` 失败文案、请求指纹的外层顺序） | measured（F140/F141：9 case；`create(false)` = main、`create(true)` = test；F141 三次变异） | 逐字节 |
| `PublicRsaKeySharedCdn` 的 add / get / drop / has 生命周期 | measured（F142/F143：21 行脚本输出；`add_rsa` 的按指纹去重在现有接口下不可观察，写在 F142 里） | 逐字节（去重分支 unmeasured） |
| `tdutils::BufferSlice` 的所有权语义（`clone` 共享 / `copy` 深拷贝 / `as_mutable_slice` 无 COW / `confirm_read` / `truncate` / `after`） | measured（F144/F145：34 行脚本，三次变异分别打中别名、窗口推进、`begin_` 偏移） | 别名（写一处读两处） |
| `td/telegram/net/DcId` 的值面（静态 `is_valid` / `create` / `from_value`、`is_empty` / `is_main` / `is_exact`、`==` / `<`、`operator<<` 的五个分支） | measured（F147/F148：273 行，含 13 个 int32 边界 + 40 个固定随机值；`get_raw_id` / `internal` / `external` 的 CHECK 分支 unmeasured） | 逐字节 |
| `tdutils::Slice` 的视图操作（`remove_prefix` / `remove_suffix` / `substr` 的静默截断 / `truncate` 只缩不涨） | measured（F149/F150：119 行 + 17 个 `--check` 例，其中 12 个越界 abort、5 个 `n == size` 对照；F150 三次变异） | 逐字节 + 判定（abort 与否） |
| `tdutils::Slice` 的查找与比较（`find` / `rfind` 的 `npos`、`==` / `!=`、`<` 的 unsigned 字节序与前缀规则） | measured（F151/F152：595 行，17 载荷 × 9 字节 × 2 + 17×17 比较；F152 三次变异分别打中末字节、signedness、前缀长度） | 逐字节 |
| `tdutils` 的前后缀判定（`begins_with` / `ends_with`，`misc.h` 的自由函数） | measured（F153/F154：578 行，17 个载荷的两两有序对 × 2；超长 affix 短路与空 affix 的 one-past-end 零长 slice 都覆盖；F154 三次变异） | 逐字节 |
| `tdutils::Slice` / `MutableSlice` 的 `back()` / `operator[]`（合法域）与 `data`/`begin`/`end`/`ubegin`/`uend` 的位移一致性 | measured（F155/F156：106 行 + 5 个 `--check` 例，8 个载荷 × 两类视图 × 两种移位；空 slice 的 `back()` abort 单独判，越界 `operator[]` 是 UB 记 unmeasured） | 逐字节 + 判定（abort 与否） |
| `tdutils` 的 `Hash.h`（`AbslHash` / `TdHash` / `Hasher`，`TD_HAVE_ABSL 0` 配置） | measured（F157/F158：70 行，i32/i64/u32/u64/bool/char/uchar/pair 与 Hasher 链；符号扩展、`char` 有符号、pair 无序性是判据核心；absl 配置与 Slice/string 特化 unmeasured） | 逐字节 |
| `tdutils` 的 `SliceHash`（`uint32` 累加器，`result * 123456789 + c`） | measured（F159/F160：28 行，14 个载荷 × `Slice` 与 `MutableSlice → Slice` 两条路；2^32 回绕、`char` 符号扩展、空 slice = 0、顺序敏感都在判据里；另用独立 Python 公式反算 oracle） | 逐字节 |
| `tdutils::PathView`（构造 + 五个名字/扩展名访问器 + `parent_dir`/`parent_dir_noslash` + `is_dir`/`is_absolute` + `relative` + `dir_and_file`） | measured（F161/F162：54 行，34 条路径 + 9 组 relative + 11 组 dir_and_file；`TD_DIR_SLASH` 取 Windows 构建的 `\`，`relative` 的字符串前缀语义与 `dir_and_file` 的两段语义都在判据里） | 逐字节 |
| `tdutils` 的字符串助手（`to_lower`/`to_upper`、`trim`、`lpad`/`lpad0`/`rpad`、`oneline`、`replace_with_spaces`、`implode`、`split`/`full_split`、字节谓词） | measured（F163/F164：88 行，输入输出全 hex；`is_space` 不含 `\f`、`oneline` 的 CRLF 合并与行首空格丢弃、`full_split` 的 `max_parts` 都是判据核心；`to_integer` 家族不在本行） | 逐字节 |
| `tdutils` 的整数解析（`to_integer` 四宽度、`to_integer_safe`、`hex_to_integer(_safe)`、`hex_decode`/`hex_encode`） | measured（F165/F166：296 行；有符号回绕/取反/夹到 MIN、safe 的逐字节往返、hex 的三条错误文案与 `MAX/16` 溢出检查都在判据里） | 逐字节 |
| `tdutils` 的 base64/base32（标准与 url 编码、解码的五条错误文案、四个 `is_*` 谓词、`base64_filter`、`base32_encode`/`base32_decode`） | measured（F167/F168：203 行；url 不补 `=`、未用位必须为 0、长度检查先于字符检查、base32 的 `Nonzero padding` 都在判据里） | 逐字节 |
| `tdutils` 的结构性 UTF-8（`check_utf8` 的 DFA、`utf8_length`、首字节谓词、`next_utf8_unsafe`、`append_utf8_character`、`utf8_truncate`/`utf8_substr`、`utf8_utf16_length`/`truncate`/`substr`） | measured（F169/F170：309 行；overlong/代理/>U+10FFFF/截断的 DFA 边界、字节-字符预算混用、`F8..FF` 在 UTF-16 计数里的不一致都在判据里；`utf8_to_lower`/`utf8_get_search_words` 现在由下方的 unicode 行判（F176），不在本行） | 逐字节 |
| `tdutils::Hints`（`add`/`remove`/改名/`set_rating`/`search`/`search_empty`/`has_key`/`key_to_string`/`size`，含两张词表） | measured（F171/F172 + F182/F183：160 行脚本 / 156 行输出，手算 cell 43 条；`(rating 升序, key 升序)`、交集、`limit` 三种形状、改名删旧词与旧转写、折叠先于转写、`search_word` 是并集而非交集、查询侧 `allow_partial=true` 都在判据里；`fix_words` 的前缀丢弃不可观察） | 逐字节 |
| `tdutils` 的 unicode 表与复合函数（`get_unicode_simple_category`、`prepare_search_character`、`unicode_to_lower`、`remove_diacritics` 的全码点扫描，`utf8_to_lower`、`utf8_get_search_words`） | measured（F176/F177：1,114,112 码点全扫 + 四张表区间端点 1653/1563/192/3490 个 + 21 `utfl` / 28 `words` 载荷 = 1,127,703 行输出，2.6 s，26 条手算 cell；`cat` 跳表只定义到 0x11FFFF、`> 0x10FFFF` 先返回 0、标点→空格 32、全角在 `remove_diacritics` 才变窄都在判据里；`utfl`/`words` 的截断尾字节越界（oracle 0xC0000409）是范围限制） | 逐字节 |

| `tdutils` 的所有权类型（`SharedSlice` 的 clone、`UniqueSharedSlice` 构造函数的偷 / 深拷贝两分支、`SharedSlice(UniqueSharedSlice)`、`UniqueSlice` / `SecureString` 的 copy / clear、`clone_as_buffer_slice` 的独立拷贝） | measured（F174/F175：69 行，14 个状态 × 5 种类型；默认构造与零长分配在公开接口上不可区分，写进 F174） | 逐字节 + 别名（写一处读两处） |

| `tdutils` 的 `StringBuilder`（整数六宽度含 MIN 进位、`char`/`signed char`/`unsigned char`/`bool`/`Slice`/字面量、`pair`/`vector`/`vector<bool>`、`FixedDouble` 的 classic-locale 定点格式化、`%p`、`push_back`/`append_char`/`pop_back`/`clear`/`size`/`as_cslice`、增长与定长截断 + error 标志） | measured（F178/F179：389 行脚本 / 355 行输出 + 7 个 abort 例，1.5 s；`%p` 是 16 位小写、负 NaN 不带符号、负 precision 等价 6 位、非可增长 builder 上整数与 `%p` 越 `end` 不报错都在判据里；Rust `{:.p}` 与 `std::ostream` 在本语料逐字节全等，非有限值与负 precision 是仅有的两处显式改写） | 逐字节 |
| `tdutils` 的 `get_word_transliterations`（en↔ru 四张表、复杂规则表序首匹配、`allow_partial` 前缀枚举、`td::unique` 排序去重） | measured（F180/F181：18,442 载荷 × 2 个 `allow_partial` 值 / 124,186 行输出，4.9 s，19 条手算 cell；`shch` 先于 `sh`、`sch` 与 `sh` 不竞争、partial 在当前位置追加且被完整匹配压掉、大写原样通过、`ь` 的空替换被 `!s.empty()` 吞掉都在判据里；另在 ABI 面有 3 条 `searchStringsByPrefix` cell，F184） | 逐字节 |
| `tdutils` 的密码学原语（`pbkdf2_sha256`、`hmac_sha256`、`AesCtrState`、`crc32`） | measured（F187/F188：458 行脚本 / 457 行输出，6.7 s；另用 `hashlib`/`hmac`/`zlib` 反算 457 个值 + RFC 7914 / RFC 4231 / NIST F.5.5 公开向量。三条 API 事实：`pbkdf2_sha256` 把 dkLen CHECK 成 32 且 `iterations > 0`（0 次是 `0xC0000409`）、`AesCtrState` 只接受 32B key + 16B iv、计数器 128 位大端带进位（全零 iv 下第 4096 字节才进位）；`crc32` 是 zlib 的反射实现） | 逐字节 |
| `tddb` binlog **写侧**（未加密：`add`/`rewrite`/`erase`/`erase_batch`/`lazy_sync`/flush/close/reopen） | measured（F185/F186：27 case 中的 20 个明文 case / 345,272 字节文件逐字节相同，1.9 s；帧几何、crc32 覆盖 `size-4`、`size%4!=0` 的 FATAL、TL 字符串 1/10/253/254→4/12/256/260、空载荷仍写 32 字节帧、`rewrite` 写目标 id、计数器不落盘（replay 只数追加事件）、**>50 KiB + 5:1 死比自动 reindex**（文件不是 append-only）都在判据里；另用 Python `zlib.crc32` 反算帧尾） | 逐字节 |
| `tddb` binlog **写侧**（加密：`AesCtrEncryption` header + 逐帧 AES-256-CTR + `change_key`） | measured（F189/F190：7 个加密 case / 201,168 字节，0.9 s；每 case 五条判据——解码帧序列、C++ `binlog_dump` 交叉读、Rust `binlog_head` 交叉读、长度自洽、Python 从 salt 重算 `key`/`key_hash`。范围限制：随机 IV 使两次运行共享恰好 33 字节前缀（28 字节帧头 + 清零 flags + `0x20` salt 长度），密文其余部分每次不同；对同对象二次 `init` 会崩（`0xC0000005`），按 `TdDb` 的用法用新对象重开） | 结构 + 交叉读 |
| `tddb` KV 层（`BinlogKeyValue<Binlog>` 的 set/erase/erase_batch/erase_by_prefix/访问器/external_init_* + 三档 magic，`SeqKeyValue` 序号语义） | measured（F191/F192：21 case / 884,208 字节（含 4 份交叉读副本），1.84 s；每 case 四条判据——文件逐字节、narration 逐行、C++ `attach` 读 Rust 文件、Rust `attach` 读 C++ 文件。判据事实：帧 id ≠ 序号、`Rewrite` 目标是该 key 上一次事件的 id、`get` 对「缺/空/删」都返回 `""`（只有 `isset` 与帧类型能分）、`init` **不过滤 magic**（外来类型会变活条目，TdDb 的 `default: LOG(FATAL)` 才是闸门）、magic 是 per-init 的。范围限制：`erase_by_prefix` 按 `WaitFreeHashMap` 遍历序写帧，语料限制成每次最多一个匹配） | 逐字节 + 交叉读 |
| `TdDb` 路径与 key 派生（`as_db_key`、`check_parameters`、两个匿名命名空间的路径模板） | measured（F193/F194：37 行脚本 / 35 行输出，0.2 s；判据 = stdout 逐字节 + **目录树快照**。判据事实：`check_parameters` 是 private（oracle 用 `#define private public`）、`mkpath` 只按 `\\` 切分、`mkdir` 把 183 当成功所以普通文件能当目录、`realpath` 是纯词法 `GetFullPathNameW`；两个路径模板没有 oracle，由 selftest 按源码断言） | 逐字节 + 目录树 |

| `ObfuscatedTransport` 的发送/接收状态机（64 字节头与拒绝循环、magic/dc、双向密钥派生与 proxy secret 的 SHA-256 混合、随机 padding、quick ack、TLS 记录的 14/17 前缀与 2878 拆分、read 的 4 字节框架与 TLS 剥壳） | measured（F429：7 case + 2 check / 103 行语料 / 164 行输出，`PASS cases=7 checks=2`，0.73 s；16 条手算 cell + 2 条派生预测。判据事实：可见头是 `plain[0..56]`、标签 56..64 是密文；`try_cnt<10` 第 10 次 abort；TLS 跳过全部检查；quick ack 的 payload 字节留在流里；坏 TLS 前缀永久关闭输入） | 逐字节（RNG 用固定字节队列 / xorshift 注入；CTR 不自证，只两侧比） |

## 边界之外（永久不在本仪器范围）

| 模块 | 行数 | 原因 |
|---|---|---|
| `tddb` | 4,792 | 在 C ABI 之下，互操作需 C++ ABI；binlog 读侧已由上方「存储面」单独覆盖 |
| `td/mtproto` | 7,443 | 同上 |
| `tdactor` | 5,695 | 同上 |
| `tdutils` | 48,142 | 同上 |

## 定义级覆盖率（`docs/port-ledger.md`，round 97 起）

| 面 | 状态 | 判据 / 缺口 |
|---|---|---|
| TDLib 的 C++ 函数定义：`td/`、`tddb/`、`tdutils/` 的 `.cpp`（去 `auto/`、vendored `sqlite/`、上游 `test/`、`benchmark/`；头文件 inline 不计） | measured（F412/F413：口径与全部数字**只在 `docs/port-ledger.md` 里**，此处不再硬编码。勘误：本行原写「11,484 个定义 / 507 个文件 / 221,495 行，其中 413 个（3.6%）已判、9,058 行（4.1%)」——那是 round 97 结清**重建前**的口径；结清行写进 `facts.md` 后重建变成 417 / 9,112，因为本文件与 `facts.md` 本身就是判据来源） | **这是上界**：名字撞车（`get`、`is_valid`）会把未判算成已判，真值只会更低；`check` 在门禁里保证 ledger 自身不漂（`FAIL` 时打印第一个 `DRIFT line N`），但**不检查别处引用的数字**，所以引用一律指回 ledger |
