# SPEC（as-built）— `td/telegram` 值类型面（`Usernames`、`MessageId`、`DialogId`、topic ids）

> **版本**：基座 commit `1b9efe84d`（master，判定基座）× oracle `libtdjson.dll` md5 `0398814038978aaeef7f8d6ac62bb8ff`（同一基座的 C++ 构建）。文件名里的 hash 就是版本：基座或 oracle 漂移 ⇒ 按新 hash 另起 `docs/SPEC-<新hash>-<area>.md`，本文件置「过期」，不原地改数字。
>
> **as-built 规格，不是 to-build。** 它只记录「已判过、数字可复现」的现状，供接手方当底图。
> 台账行：`docs/facts.md` F205–F223（值类型）+ F234–F242、F249–F273（对象 / 几何 / 声音 / 来源 / 过滤 / 枚举映射 / 照片面）。
> 静态加密（`SecureStorage`，F244–F247）记在存储面那份：`docs/SPEC-1b9efe84d-tddb-write-side.md` §3。

## 1. 定义域

| 项 | 值 |
|---|---|
| C++ 源 | `td/telegram/Usernames.{h,cpp}`（409 行）：构造分类、六个改值操作、`check_validness`、五个 `can_*` 谓词、`operator<<` |
| C++ 源（`MessageId`） | `td/telegram/MessageId.{h,cpp}`（253 行）+ `ServerMessageId.h` / `ScheduledServerMessageId.h` 的区间常量：三种构造、两个有效性区间、`get_type`、`prev/next` 进位、调度 date/server 拆解、`operator<<` |
| C++ 源（`DialogId`） | `td/telegram/DialogId.{h,cpp}`（211 行）+ `UserId.h` / `ChatId.h` / `ChannelId.h` / `SecretChatId.h` 的 MAX/MIN 常量：六个构造、五段负区间、四个取值、五个 `get_dialog_ids` 重载、`operator<<` |
| C++ 源（topic ids） | `td/telegram/ForumTopicId.h`（98 行）+ `td/telegram/SavedMessagesTopicId.{h,cpp}`（纯值部分）：`is_valid`/`get`/`==`/`operator<<`、`general()`、与 `MessageId` 的往返、`get_unique_id`/`is_author_hidden`、三种打印 |
| 传入结构 | `telegram_api::username`（生成类，判据只读 `username_`/`active_`/`editable_`/`deletable_`/`expired_` 五个字段） |
| C++ 源（`FormattedDate`） | `td/telegram/FormattedDate.{h,cpp,hpp}`（193 + 40 + 24 行）：两条 `get_formatted_date`（`date_format` 字符串 / `td_api::DateTimeFormattingType`）、七 bool 构造器、`get_date_time_formatting_type_object`、`get_input_message_entity_formatted_date`、`get_input_text_date`、`operator==` 与 `operator<<`；`date_flags` 是六位掩码（Relative 1 / ShortTime 2 / LongTime 4 / ShortDate 8 / LongDate 16 / DayOfWeek 32） |
| C++ 源（`ReactionType`） | `td/telegram/ReactionType.{h,cpp}`（101 + 236 行）：一个字符串编码四态（`""` / emoji / `#` + base64(8 B LE i64) / `$`）、两个解码构造器（`telegram_api::Reaction` / `td_api::ReactionType`）、`paid()`、三条出口（`get_input_reaction` / `get_reaction_type_object` / `get_update_default_reaction_type`）、`get_hash`、`get_reaction_types_hash`、`operator<` 与 `operator<<`；**头文件里没有 `Td`** |
| C++ 源（`ChatReactions`） | `td/telegram/ChatReactions.{h,cpp}`（`store`/`parse` 在 `.hpp:12-51`）：五位 flags + 可选 `vector<ReactionType>`（`int32` count + 每元素字符串）+ 可选 `int32` limit；struct 字段全公开，`empty()` 只看 `reaction_types_` / `allow_all_regular_` / `paid_reactions_available_`；读侧的 count 守卫在 `tdutils/td/utils/tl_helpers.h:165-175` |
| C++ 源（`DialogFilter`） | `td/telegram/DialogFilter.{h,cpp}`（`store`/`parse` 在 `.hpp:16-108`）：16 位 flags（5 位由数据算出）+ filter id + title `FormattedText` + 三组 `InputDialogId` + color id；`parse` 末尾 `keep_only_custom_emoji` 只留 `CustomEmoji` 实体；字段全私有（探针用 `-fno-access-control`） |
| C++ 源（`MessageOrigin`） | `td/telegram/MessageOrigin.{h,cpp,hpp}`（101 + 172 + 79 行，`store`/`parse` 在 `.hpp:16-67`）：5 位 flags 全由数据算出（`is_valid` / 非空串），载荷按同序 = `int64` user / `int64` dialog / `int64` message / 两条 string；`parse` 读完 dialog 立刻 CHECK Channel（`store` 不查）；`UserId::parse` 按 `parser.version()` 选 `int64`/`int32`（33 分界）；对象面要 `Td`/`G()`，记 unmeasured |
| C++ 源（`MessageTopic`） | `td/telegram/MessageTopic.{h,cpp,hpp}`（169 + 319 + 78 行，`store`/`parse` 在 `.hpp:16-78`）：5 位 flags 全由数据算出（`type_ != None`、三个 `is_valid()`、`ForumTopicId::is_valid()` = `id > 0`），载荷按同序 = `Type`(`int32`，enum 重载不校验) / dialog(`int64`) / message(`int64`) / forum topic(**`int32`**) / saved topic(`int64`)；没有 CHECK，无 abort 对；对象面要 `Td`，记 unmeasured |
| C++ 源（`InlineKeyboardButton`） | `td/telegram/InlineKeyboardButton.{h,cpp,hpp}`（118 + 508 + 100 行，`store`/`parse` 在 `.hpp:18-100`）+ `td/telegram/KeyboardButtonStyle.hpp:14-46`：`store` 恒写 5 位 flags + `type_`(`int32`) + 可选 id/user(`int64`) + text + 可选 forward/data/style（style 两位 flags + 可选 `int32` type + 可选 `int64` emoji，`is_valid` = `!= 0`）；`parse` **两套布局**（`>= 35` 读 flags；否则 type → 只有 `UrlAuth` 读 id，`>= 33` 用 `int64`、否则 `int32` → text → data **无条件**）；无 CHECK；对象面要 `Td`/`UserManager` |
| C++ 源（`BackgroundType`） | `td/telegram/BackgroundType.{h,cpp,hpp}`（162 + 509 + 94 行，`store`/`parse` 在 `.hpp:14-94`）：7 位 flags（`is_blurred`/`is_moving` 直抄，`has_fill`/`has_intensity`/`is_gradient`/`is_freeform_gradient`/`has_theme_name` 算出）；`BackgroundFill::get_type()` 判序 = `third_color_ != -1` → Freeform，`top == bottom` → Solid，否则 Gradient（`fourth_color_` 只参与 `==`）；载荷 = `type_`(`int32`) + 四色（freeform）或 top(+bottom+rotation)（gradient）+ intensity + theme；`parse` 的 Solid 分支把 top 抄进 bottom；默认 `type_ = Fill`、两个附加色 = -1；无 CHECK |
| C++ 源（`ForumTopicEditedData`） | `td/telegram/ForumTopicEditedData.{h,cpp,hpp}`（`store`/`parse` 在 `.hpp:14-59`）：6 位 flags（4 位直抄 + `has_title` + `has_icon_custom_emoji_id` = `!= 0`）+ 可选 title（string）+ 可选 emoji（`int64`）；`edit_is_hidden_` **不进 wire**（store 的 STORE_FLAG 列表里没有它、parse 也不读），在这对函数里不可观察；无 CHECK |
| C++ 源（`ForumTopicInfo` / `ForumTopicIcon`） | `td/telegram/ForumTopicInfo.{h,cpp,hpp}`（`store`/`parse` 在 `.hpp:15-53`）+ `td/telegram/ForumTopicIcon.{h,cpp,hpp}`（`.hpp:14-41`）：Info 的 4 位 flags 全是直抄（无算出位），载荷 = dialog(`int64`) / topic(`int32`) / title(string) / icon(嵌套) / date(`int32`) / creator(`int64`)；Icon 1 位 flags（emoji `!= 0`）+ color(`int32`，对象默认 `0x6FB9F0`，parse 总是覆盖) + 可选 emoji(`int64`)；无 CHECK |
| C++ 源（`CurrencyAmount` / `StarAmount` / `TonAmount`） | `td/telegram/CurrencyAmount.{h,cpp,hpp}`（`store`/`parse` 在 `.hpp:15-47`）+ `StarAmount.hpp:14-27` + `TonAmount.hpp:14-27`：2 位算出 flags（`star_amount_ != StarAmount()`、`ton_amount_ != TonAmount()`，默认全 0 即不写）+ `type_`(`int32`，不校验) + 可选 StarAmount（`int64` count + **`int32`** nanograms）+ 可选 TonAmount（`int64`）；无 CHECK |
| C++ 源（`KeyboardButton` / `RequestedDialogType`） | `td/telegram/KeyboardButton.hpp:18-55` + `td/telegram/RequestedDialogType.hpp:14-97`：KeyboardButton 3 位算出 flags + `type_`(`int32`) + text + 可选 url/可选 RDT（`unique_ptr` 重载无 null 标记）/可选 style，`parse` 有 35 分界（老布局只读 type + text）；RDT 15 位 flags（10 直抄 + `max_quantity != 1` + 两条字符串）+ type/button_id(`int32`) + 两份 `AdministratorRights`（**unmeasured**）/max_quantity/两条字符串 |
| C++ 源（`BusinessWorkHours` / `WorkHoursInterval`） | `td/telegram/BusinessWorkHours.hpp:14-45` + 嵌套 `BusinessWorkHours.h:44-62`：flags 段**零位**（`store` 恒写 `uint32` 0；`parse` 的 `bit_offset_parse = 0` 让**任何**置位都报 `Invalid flags`、`errpos=4`）+ `vector<WorkHoursInterval>`（`int32` count，每项两个 `int32`）+ `time_zone_id`（TL string）；`sanitize_work_hours`/`combine_work_hour_intervals` 只在构造器里跑，wire 侧负分钟/乱序/重叠原样往返；vector 的 count 与**剩余字节数**比较而不是 `count * 8`；无 CHECK |
| C++ 源（`BotVerifierSettings`） | `td/telegram/BotVerifierSettings.hpp:16-58`：3 位 flags（bit0 `has_description` / bit2 `has_description_entities` 由数据算出，bit1 `can_modify_custom_description_` 直抄）+ icon（`CustomEmojiId` 的裸 `int64`，不校验）+ company(string) + 可选 text + 可选 `vector<MessageEntity>`；字段直接读写，**不走** `FormattedText` 的 pair，所以 parse 侧不跑 `remove_empty_entities`（越界/空实体原样往返）；entity 宽度按已判的 `MessageEntity`；无 CHECK |
| C++ 源（`UnreadMessageReaction`） | `td/telegram/MessageReaction.hpp:80-98`：1 位直抄 flags（`is_big_`）+ `ReactionType`（一条 TL string：`""`/emoji/`#`+base64/`$`）+ `sender_dialog_id_`（裸 `int64`）；`ReactionType::store` 首行 `CHECK(!is_empty())` 给出唯一 abort 对；`parse` 读完两字段后才拒空 reaction（`Invalid unread message reaction`），被拒对象不可写回（`restore=-`） |
| C++ 源（`WebDomainException`） | `td/telegram/WebDomainException.hpp:14-40`：1 位**算出** flags（`has_favicon_custom_emoji_id` = `CustomEmojiId::is_valid()`，即 `id != 0`，`-1` 也算）+ `domain_`/`url_`/`title_` 三条 TL string + 可选 `int64` emoji；无 CHECK，空对象 16 字节 |
| C++ 源（`WebBrowserSettings`） | `td/telegram/WebBrowserSettings.hpp:14-52`：4 位 flags（bit0/bit1 直抄、bit2/bit3 由两个向量非空算出）+ 可选 external `vector<WebDomainException>` + 可选 inapp 向量 + **恒在最后的 `int64 hash_`**；空对象恰 12 字节；无 CHECK |
| C++ 源（`TempPasswordState`） | `td/telegram/TempPasswordState.hpp:14-28`：**没有 flags**，wire = `temp_password`（TL string）+ `valid_until`（`int32`）；`store` 首行 `CHECK(has_temp_password)` 是唯一 abort 面；`parse` 无条件置 true 且不校验空密码 ⇒ 空串往返恒等、失败也能写回；空对象 8 字节 |
| C++ 源（`TranscriptionInfo`） | `td/telegram/TranscriptionInfo.hpp:14-26`：**没有 flags**，wire = `transcription_id_`（裸 `int64`）+ `text_`（TL string），空对象 12 字节；**两条 abort 对**——`store` 的 `CHECK(is_transcribed())` 与 `parse` 读完两字段后的 `CHECK(transcription_id_ != 0)`（id 读成 0 都是进程死，不是 `set_error`）；text 不校验 |
| C++ 源（`StarSubscriptionPricing`） | `td/telegram/StarSubscriptionPricing.hpp:14-30`：flags 段**零位**（`store` 恒写 `uint32` 0，`parse` 任何置位报 `Invalid flags`、`errpos=4`）+ `period_`(`int32`) + `amount_`(`int64`)，两者都不校验（`is_empty()` 只在对象面）；无 CHECK；空对象 16 字节 |
| C++ 源（`TonNftAttribute`） | `td/telegram/TonNft.hpp:24-38`：flags 段**零位** + `trait_type_`/`value_` 两条 TL string（都不校验，空串与任意字节原样）；无 CHECK；空对象 12 字节；`TonNft` 本身要 `storer.context()`，不在本 lane |
| C++ 源（`EmojiGroupList` / `EmojiGroup`） | `td/telegram/EmojiGroup.hpp:14-63`：列表 = langs(string) + hash(`int32`) + `vector<EmojiGroup>`（`next_reload_time_` 不进 wire）；组 = 3 位 flags（bit0/bit1 直抄、bit2 由 emojis 非空算出）+ title(string) + 裸 `int64` icon + 可选 `vector<string>`；**parse 有版本分支**（`< 53` 不读 flags、`has_emojis` 恒真，`store` 恒写 flags）；无 CHECK；空列表 12 字节 |
| C++ 源（`StickerMaskPosition`） | `td/telegram/StickerMaskPosition.hpp:14-28`：**没有 flags**，wire = `point_`(`int32`) + `x_shift_`/`y_shift_`/`scale_` 三个 `double`；double 是 `store_binary` 的 8 字节 LE 原始位型，`fetch_double` 同 `memcpy` ⇒ 判据比**64 位位型**（NaN/±inf/`-0.0`/次正规逐字节等价）；无 CHECK；空对象 28 字节 |
| 依赖 | `tdutils` 的 `check_utf8` 与 `StringBuilder`（vector 打 `{a, b}`）；**不碰** `Td`、actor、scheduler |
| 语言/构建 | C++（oracle：`C:/tmp/td-build/libtdcore.a` + `libtdapi.a`）对 Rust（`rust/src/bin/usernames_probe.rs`） |
| oracle 探针 | `C:/tmp/td-probe/usernames_probe.exe`，源码 `tools/fixtures/usernames_probe.cpp`，完整 g++ 命令行在文件头 |
| 判定基座 | C++ 提交 `1b9efe84d`；oracle 指纹即基座构建（`libtdjson.dll` md5） |

## 2. 可复现现状

```bash
cd C:/projects/td
uv run python tools/usernames_diff.py --selftest    # 21 case + 1 check / 146 行语料 / 242 行输出，0.9 s
uv run python tools/message_id_diff.py --selftest   # 8 case + 4 check / 268 行语料 / 430 行输出，1.1 s
uv run python tools/dialog_id_diff.py --selftest    # 7 case + 4 check / 199 行语料 / 302 行输出，0.9 s
uv run python tools/topic_id_diff.py --selftest     # 5 case（4 + 1 abort）/ 34 行语料 / 56 行输出，0.4 s
uv run python tools/formatted_date_diff.py --selftest  # 7 case / 101 行语料 / 188 行输出，0.30 s
uv run python tools/reaction_type_diff.py --selftest    # 11 case + 3 check / 103 行语料 / 184 行输出，1.1 s
uv run python tools/dialog_filter_diff.py --selftest    # 1 case / 16 行语料 / 30 行输出，0.04 s
uv run python tools/message_origin_diff.py --selftest   # 1 case + 6 check / 34 行语料 / 66 行输出，1.5 s
uv run python tools/message_topic_diff.py --selftest    # 1 case / 28 行语料 / 54 行输出，0.08 s
uv run python tools/inline_keyboard_button_diff.py --selftest  # 1 case / 26 行语料 / 50 行输出，0.07 s
uv run python tools/background_type_diff.py --selftest         # 1 case / 24 行语料 / 46 行输出，0.07 s
uv run python tools/forum_topic_edited_data_diff.py --selftest # 1 case / 15 行语料 / 28 行输出，0.09 s
uv run python tools/forum_topic_info_diff.py --selftest        # 1 case / 14 行语料 / 26 行输出，0.09 s
uv run python tools/currency_amount_diff.py --selftest         # 1 case / 16 行语料 / 30 行输出，0.09 s
uv run python tools/keyboard_button_diff.py --selftest         # 1 case / 27 行语料 / 52 行输出，0.07 s
uv run python tools/business_work_hours_diff.py --selftest     # 1 case / 28 行语料 / 54 行输出，0.07 s
uv run python tools/bot_verifier_settings_diff.py --selftest   # 1 case / 29 行语料 / 58 行输出，0.07 s
uv run python tools/unread_message_reaction_diff.py --selftest # 1 case + 1 check / 16 行语料 / 30 行输出，0.2 s
uv run python tools/web_domain_exception_diff.py --selftest     # 1 case / 16 行语料 / 30 行输出，0.05 s
uv run python tools/web_browser_settings_diff.py --selftest    # 1 case / 18 行语料 / 34 行输出，0.05 s
uv run python tools/temp_password_state_diff.py --selftest     # 1 case + 1 check / 14 行语料 / 26 行输出，0.3 s
uv run python tools/transcription_info_diff.py --selftest       # 1 case + 2 check / 12 行语料 / 22 行输出，0.3 s
uv run python tools/star_subscription_pricing_diff.py --selftest # 1 case / 14 行语料 / 26 行输出，0.05 s
uv run python tools/ton_nft_attribute_diff.py --selftest       # 1 case / 13 行语料 / 24 行输出，0.04 s
uv run python tools/emoji_group_list_diff.py --selftest        # 1 case / 13 行语料 / 24 行输出，0.04 s
uv run python tools/sticker_mask_position_diff.py --selftest    # 1 case / 13 行语料 / 24 行输出，0.04 s
```

实测（2026-11-28）：`PASS cases=21 checks=1 lines=242`，`corpus md5=c0cb8ba7e1d426f9cac0550c443a8a43`；冷构建后首跑 16.6 s。四条判据全跑不短路（narration 逐行、FLOOR、abort 对、8 条手算 cell）。

round 78 新增：

```bash
uv run python tools/sticker_format_diff.py --selftest         # 6 case + 9 check / 66 行语料 / 120 行输出，1.7 s
uv run python tools/user_privacy_setting_diff.py --selftest  # 5 case + 2 check / 52 行语料 / 86 行输出，0.5 s
```

## 3. 判据

| lane | 判据形态 | 规模（实测） | fact |
|---|---|---|---|
| `usernames` | narration 逐行 + FLOOR + abort 对 + 手算 cell | 21 case + 1 check / 242 行 | F205–F207 |
| `message_id` | narration 逐行 + FLOOR + 四条 abort 对 + 手算 cell | 8 case + 4 check / 430 行 | F208–F210 |
| `dialog_id` | narration 逐行 + FLOOR + 四条 abort 对 + 手算 cell | 7 case + 4 check / 302 行 | F212–F214 |
| `topic_id` | narration 逐行 + FLOOR + 一条 abort + 手算 cell | 5 case（4 + 1 abort）/ 56 行 | F221–F223 |
| `td_api_objects`（`get_usernames_object` / `get_message_id` 两段） | narration 逐行（JSON 逐字节）+ FLOOR + abort 对 + 手算 cell | 5 case + 1 check / 100 行（与 text-transforms 的 `get_outline_object` 共用一条 lane） | F234–F237 |
| `message_search_filter`（搜索过滤器） | narration 逐行 + FLOOR + 七条 abort 对 + 手算 cell | 6 case + 7 check / 202 行 | F259–F262 |
| `photo_size_source`（文件来源） | narration 逐行 + FLOOR + 四条 abort 对 + 手算 cell | 8 case + 4 check / 114 行 | F254–F257 |
| `notification_sound`（通知声音） | narration 逐行（原始字节）+ FLOOR + 两条 abort 对 + 手算 cell | 9 case + 2 check / 134 行 | F249–F252 |
| `media_geometry`（`Dimensions` + `MediaAreaCoordinates` + `MediaArea`） | narration 逐行（64 位位型 + 六位小数 + `areaPosition` JSON）+ wire 面（坐标的 `st`/`p`、`MediaArea` 的 `mas`/`map`/`mapold`）+ FLOOR + 四条 abort 对 + 手算 cell | 5 case + 4 check / 182 行 | F239–F242、F480–F482、F484–F485 |
| `top_dialog_category`（枚举映射：`TopDialogCategory` + `NotificationGroupType`） | narration 逐行 + FLOOR + 八条 abort 对 + 手算 cell | 6 case + 8 check / 96 行 | F264–F267 |
| `dialog_photo`（照片面，只判不碰 `FileManager` 的 11 个函数） | narration 逐行 + FLOOR + 手算 cell（**无 abort 对**：这半没有 CHECK 路径） | 9 case / 88 行 | F270–F273 |
| `formatted_date`（日期格式化：两条解析路径 + 三条映射出口） | narration 逐行 + FLOOR + 22 条手算 cell，**无 abort 对**（唯一的 `UNREACHABLE` 不可达） | 7 case / 101 行语料 / 188 行输出 | F282–F285 |
| `reaction_type`（反应类型：四种编码 + 两条解码 + 三条出口 + 两个 hash，含 emoji 分支；外加 `ChatReactions` 的 wire 面） | narration 逐行 + FLOOR + **一组 abort 对**（`#zz` / `#abc` 各撞一条 CHECK，正常 custom 为对照）+ 23 条手算 cell + **8 条 `hashlib` 反算 cell** + `cr`/`crp` 的向量形状（`int32` count + 每元素字符串、count 守卫、limit、空元素不能回写） | 11 case + 3 check / 103 行语料 / 184 行输出 | F287–F290、F298–F300、F487–F488 |
| `dialog_filter`（聊天文件夹：16 位 flags + 标题实体 + 三组 `InputDialogId` + color） | narration 逐行 + FLOOR + 手算 cell（**无 abort 对**：`store`/`parse` 没有 CHECK 路径）+ 2 条派生预测；`parse` 的 `keep_only_custom_emoji` 与 `color_id != -1` 是判据核心 | 1 case / 16 行语料 / 30 行输出 | F493–F494 |
| `message_origin`（消息来源：5 位算出的 flags + 三个 id + 两条串） | narration 逐行 + FLOOR + **六条 abort 对**（chat / user / secret / zero-channel / none / truncated，`parse` 侧 CHECK Channel）+ 10 条手算 cell + 3 条派生预测（`st` 长度、`ok`↔`errpos`、restore 的 flags 只含声明位） | 1 case + 6 check / 34 行语料 / 66 行输出 | F496–F497 |
| `message_topic`（消息话题：5 位算出的 flags + `Type` / dialog / message / forum / saved） | narration 逐行 + FLOOR + 手算 cell（**无 abort 对**：`store`/`parse` 没有 CHECK 路径）+ 3 条派生预测；`Type` 是未校验的 `int32`（`0` 被丢、`7`/`-1` 保留），forum topic 是 `int32` 而同序的 message/saved 是 `int64`，这两点是判据核心 | 1 case / 28 行语料 / 54 行输出 | F499–F500 |
| `inline_keyboard_button`（内联键盘按钮：5 位 flags + 两套 parse 布局 + style） | narration 逐行 + FLOOR + 手算 cell（**无 abort 对**）+ 3 条派生预测（`st` 长度、`ok`↔`errpos`、restore 至少 12 字节且 flags 只含声明位）；`AddKeyboardButtonFlags`(35) 与 `Support64BitIds`(33) 两个版本分界、老布局 `data` 无条件读、`store` 与版本无关（int32 id 长成 int64）是判据核心 | 1 case / 26 行语料 / 50 行输出 | F502–F503 |
| `background_type`（背景类型：7 位 flags + `BackgroundFill` 类型判定） | narration 逐行 + FLOOR + 手算 cell（**无 abort 对**）+ 3 条派生预测（`st` 长度、`ok`↔`errpos`、restore 至少 8 字节且 flags 只含声明位）；算出的 5 位与 `get_type()` 的判序、`parse` 的 Solid 抄写、三种「wire 与数据不一致」的坍缩（gradient 两色相等 → solid、freeform 第三色 -1 → solid/gradient、freeform 两色相等仍是 freeform）是判据核心 | 1 case / 24 行语料 / 46 行输出 | F505–F506 |
| `forum_topic_edited_data`（话题编辑数据：6 位 flags + 可选 title/emoji） | narration 逐行 + FLOOR + 手算 cell（**无 abort 对**）+ 3 条派生预测；`edit_is_hidden_` 不进 wire（两个只差这一位的对象输出相同，是等价 cell）、emoji 判据是 `!= 0`（`-1` 有效）、高位与截断的 `errpos` 是判据核心 | 1 case / 15 行语料 / 28 行输出 | F508–F509 |
| `forum_topic_info`（话题信息：4 位直抄 flags + 固定载荷 + 嵌套 icon） | narration 逐行 + FLOOR + 手算 cell（**无 abort 对**）+ 3 条派生预测；icon 的对象默认色 `0x6FB9F0` 只在 `st ... - ...`（不覆盖）时可见——这条是「假变异」发现后补的语料；icon 内部错误 `errpos=24/28`、截断 topic `errpos=12` 是判据核心 | 1 case / 14 行语料 / 26 行输出 | F511–F512 |
| `currency_amount`（币种金额：2 位算出 flags + 嵌套 Star/Ton） | narration 逐行 + FLOOR + 手算 cell（**无 abort 对**）+ 3 条派生预测；`has_star_amount` 是整对象比较（只有 nanograms 非 0 也算非空）、StarAmount 的 `int64`+**`int32`** 宽度混搭、`type_` 不校验是判据核心；截断的 `errpos` 4/8/16/0 | 1 case / 16 行语料 / 30 行输出 | F514–F515 |
| `keyboard_button`（键盘按钮：3 位算出 flags + 35 分界 + 嵌套 RDT） | narration 逐行 + FLOOR + 手算 cell（**无 abort 对**）+ 3 条派生预测；`has_requested_dialog_type` 来自指针非空（无 null 标记）、35 分界两套布局、RDT 的 `max_quantity != 1` 位在 `max_quantity = 1` 的 wire 上回写时消失，是判据核心；RDT 的 `AdministratorRights`（bit10/11）记 unmeasured，Rust 侧显式 assert 拒绝而不是静默跳过 | 1 case / 27 行语料 / 52 行输出 | F517–F518 |
| `sticker_format`（枚举映射：`StickerFormat` 九函数） | narration 逐行 + FLOOR + 九条 abort 对 + 手算 cell | 6 case + 9 check / 66 行语料 / 120 行输出 | F302–F303、F306 |
| `user_privacy_setting`（枚举映射：四张 14 行映射 + nullptr 的 400） | narration 逐行 + FLOOR + 两条 abort 对 + 34 条手算 cell（含结构断言） | 5 case + 2 check / 52 行语料 / 86 行输出 | F304–F305、F307 |

判据句（每条都是验收）：

- `uv run python tools/usernames_diff.py --selftest` → `PASS cases=21 checks=1 lines=242`；
- `usernames_probe --check reorder_missing` → 两侧都 abort（`CHECK(result.has_editable_username())`，rc `3221226505`）；
- 同一份语料连跑两次 oracle → 输出逐行相同（FLOOR）。

语料覆盖的判据事实（F206）：

1. `first_username` 非空且 records 为空 → `active={first}`、`editable_username_pos_=0`；两者同时非空 → `LOG(ERROR)` 后留空对象（不 CHECK）。
2. `deletable` 先把该条 `editable` 清掉，名字仍进 `active`。
3. 只有第一条 `editable` 被采纳；后面的降级进 `other_editable`，并保持原 `active`/`disabled` 归属。
4. `active=0` 的 editable 走 `disabled` 数组下标 + `is_editable_username_disabled_`。
5. 打印格式 `Usernames[<editable>, active {...}, ...]`：**没有 editable 时仍带前导逗号**（`, active`）。
6. `check_validness` 任何非法（空名、非法 UTF-8、重复、位置越界）→ 整个对象作废成空。
7. `reorder_to` **不复制** `is_editable_username_disabled_`：disabled 可编辑对象 reorder 后 `pos` 指进 `active` → 越界 → 作废；reorder 丢掉 editable 用户名 → `CHECK` abort。
8. `toggle` 对未知名为安全早退（`can_toggle` 先闸，尾部 `UNREACHABLE` 走不到）；`add_secondary` 前插并偏移可编辑位置；`delete_secondary` 可经 `toggle(true, ...)` 复活可编辑名。

`MessageId` 的判据事实（F209）：

9. 普通 ID 只有「低 20 位为零」或「低 2 位是 1/2」才 valid；其余是 `invalid message <raw>`，scheduled 而类型不在 {4,5,6} 是 `scheduled invalid message <raw>`。
10. `operator<<` 的 local / yet-unsent 尾巴是 `. + 低 20 位原值`（`local message 1.2`），不是 local 序号。
11. 调度日期 = `(id >> 21) + 2^30`；调度 server id = `(id >> 3) & (2^18-1)`。
12. scheduled 的 `get_next_message_id` 不跨 server 边界（同类型 `id + 12`，升类型 `id - current + type`）；普通 ID 走 `get_next_server_message_id` 的进位。
13. `get_scheduled_server_message_id()` 先 `CHECK(is_scheduled_server())`；`is_any_server()` 对 scheduled-but-invalid 会 abort（探针里显式挡）。
14. 构造期两条 LOG 拒绝都不 CHECK：`send_date <= 2^30`、scheduled id 不在 `(0, 2^18)` 且 `force=false`，都留 0。

`DialogId` 的判据事实（F213）：

15. 五段负区间的端点开闭是核心：`[-999999999999, 0)` Chat、`[-1997852516352, -10^12)` Channel、`[-2002147483648, -2×10^12)` SecretChat、`[-4×10^12, …)` 剩余是 monoforum Channel；用户是 `(0, 2^40-1]`。
16. `-2×10^12` 本身**不是** secret chat（区间排除零 id），落到 monoforum 分支变成 Channel。
17. `-2002147483649`（比下界再小 1）不是 `None` 而是 Channel——monoforum 是最后的兜底。
18. 四个构造器都不 CHECK：非法 `UserId`/`ChatId`/`ChannelId`/`SecretChatId` 一律产出 0。
19. `operator<<` 恒为 `chat <raw id>`，与类型无关。

`ForumTopicId` / `SavedMessagesTopicId` 的判据事实（F222）：

20. `ForumTopicId::is_valid` 是 `> 0`，但 `operator<<` 对 0 和负数照样打 `topic N`；`general()` 就是 `ForumTopicId(1)`。
21. `from_top_thread_message_id` 取 `MessageId` 的 server id（`id >> 20`），`to_top_thread_message_id` 再造 `ServerMessageId`——往返后 `top=` 回到 `server message N`。
22. `MessageId` 的 `id == 0` 允许转 topic（`CHECK(id == 0 || is_server())`），其它非 server 值（`1000`、yet-unsent）abort。
23. `SavedMessagesTopicId` 三种打印：无效 `[no topic]`、`DialogId(2666000)` `[Author Hidden topic]`、其余 `[topic of <DialogId>]`；`get_unique_id` 就是内层 DialogId 的 raw id。

## 4. 不可判项 + 回流条件

| 项 | 原因 | 回流条件 |
|---|---|---|
| `store`/`parse` 序列化 | 需要 TL storer 与版本化字段布局，本 lane 只判值语义 | 接 `TlStorer` 的对拍 lane（与 `BinlogKeyValue` 的 store 同型） |
| 几何相邻值类型（`PhotoSizeSource` / `PhotoSizeType` / `Dimensions` 之外的媒体几何） | 需要更多 TL 对象与 `FileType` 装配 | 与对象面 lane 合流后再判 |
| `NotificationSound` 的 `store`/`parse` | 只接受 `LogEventStorer*`/`LogEventParser`，构造函数调 `set_context(G())`，`G()` 在非 actor 里 LOG_CHECK | 造出 `Global` 上下文或上游放开 CHECK |
| `PhotoSizeSource` 的 `store`/`parse` | 本快照里只有声明，没有定义（用即链接失败），没有可判的字节格式 | 上游补上定义后再判 |
| `MessageSearchFilter` 的 `get_message_search_filter` `UNREACHABLE` 分支 | 没有未知 `td_api::SearchMessagesFilter` 类可构造 | 上游新增/删除类时重判 |
| `PhotoSizeSource` 的 `Legacy` 与 `StickerSetThumbnail` 变体 | 没有工厂构造路径，`Variant` offset 0/4 不可达 | 上游提供构造入口 |
| `peerNotifySettings` 的平台分支 | 编译期 `TD_ANDROID`/`TD_DARWIN_*` | 只判本机构建的 `other_sound_` 分支 |
| `Td` 依赖的调用方（`UserManager` 装配、`check_username` 流程） | 需要 `Td` 与网络/状态机 | 造出 `Td` 的 seam 或按 ABI 面 indirect 判 |
| 并发/跨线程可见性 | `Usernames` 是值类型，调用方负责同步 | 不需要（纯值语义） |
| `MessageId` 的两条 order 谓词（`is_message_id_order_ascending`/`descending`） | 需要一串 `telegram_api::Message`，判的是「哪一条先违约」的日志而不是返回值 | 造多违约语料并把日志文本纳入判据 |
| `MessageId` 的 storer/parser 模板 | 序列化只有 `store_long`/`fetch_long`，但要跨版本布局 | 与 `Usernames` 的 store/parse 一起做 |
| `get_message_dialog_id` 与 `Peer`/`DialogPeer` 构造 | 需要 TL 对象 | 与 `MessageId` 的 TL 面同一条 lane |
| `DialogId` 的 storer/parser | `store_long`/`fetch_long` | 同上 |
| `FormattedDate` 的 `store`/`parse` | 只写 `date_` 与 `date_flags_` 两个 int32，没有独立语义（`.hpp` 里就是两次 `td::store`） | 与 `Usernames` 的 store/parse 一起做 TL storer 对拍 |
| `get_formatted_date(date, type_ptr)` 的 `default: UNREACHABLE()` | `DateTimeFormattingType` 只有 `Relative`/`Absolute` 两个子类，构造不出第三个 | 上游新增/删除子类时重判 |
| `reactionEmoji` 的 `UNREACHABLE()`（未知 `telegram_api::Reaction` 变体） | 生成类只有四个子类，构造不出第五个 | 上游新增 Reaction 变体时重判 |
| 吃 `Td` 的 topic 方法（topic type object / input peer / input user） | 需要 `Td` 与 user/dialog manager | 造 `Td` 的 seam，或按 ABI 面 indirect 判 |
| `SavedMessagesTopicId(DialogId, MessageForwardInfo*, DialogId)` | 需要转发信息对象 | 与 topic type object 一起做 |
| `DialogPhoto` 的 8 个 `FileManager*` 函数（`get_profile_photo` / `get_dialog_photo` / `as_dialog_photo` / `as_profile_photo` / `is_same_dialog_photo` / 三个 `*_object`） | **blocked**：`FileManager` 是 `final : public Actor` 挡派生；构造器在 `FileManager.cpp:1312` 走 `G()->use_file_database()`，无 `Td` 即 `LOG_CHECK` abort（实测 stderr `[Global.h:916][&context != nullptr && context->get_id() == Global::ID]`），内部 `Context` 虚接口无法单独使用 | 上游去掉构造器里的 `G()` 依赖，或提供可注入的 `FileManager` 接口；探针里的 `static_assert(std::is_final_v<td::FileManager>)` 会在去掉 `final` 时让重编失败 |
### wire 面 `--screen` 阻塞集（2026-12-08，F602/F603）

`python tools/wire_scan.py --screen` 把 `td/telegram/*.hpp` 里的 `template store/parse` 逐类实例化（126 类：`ok=88` / `context=27` / `other=11`）；`ok` 才可裸驱动，`hint` 列只是必要条件。阻塞的 38 类按第一错误分组：

| 组 | 类 | 原因 | 回流条件 |
|---|---|---|---|
| `context`（27） | `BackgroundInfo`、`BusinessInfo`、`BusinessIntro`、`ChatTheme`、`Game`、`InputInvoice`、`MessageInputReplyTo`、`MessageQuote`、`MessageReaction(s)`、`MessageReactor`、`MessageReplyInfo`、`ProfileShareTheme`、`ReactionManager::{Effect,Effects,Reaction,Reactions}`、`RichText`、`SendCodeHelper`、`SharedDialog`、`StarGift`、`StarGiftAttributeSticker`、`ThemeSettings`、`TonNft`、`TonWalletCard(Sticker)`、`WebApp` | 模板体或嵌套字段读 `context()`（`TlStorerUnsafe` 无该成员） | 造 `Td` seam，或上游拆掉该字段的 context 依赖 |
| `other`（11） | `DraftMessage`、`PollManager::Poll`、`PollOption`、`RepliedMessageInfo`、`RichMessage(Media)`、`StickerPhotoSize`、`ForumTopic`、`ReactionNotificationSettings`、`MessageExtendedMedia`、`StarGiftId` | LogEvent 家族（`store_message_content`/`store_draft_message_content`/`StickerSetId::store` 只对 `LogEventStorer*` 声明，`LogEventParser*` 构造器调 `G()`）、TU 内缺 `FormattedText` 声明、`ServerMessageId` 没有 `store` | 造 `Global` 上下文或拆 LogEvent 依赖；补 `ServerMessageId::store`；补 include 重扫（逐类见 F603） |

`ok=88` 中另有 22 个尚未建 lane（F604），是本仪器下一批 queue。`--screen` 不传 `-fno-access-control`，`RichMessage` 的 protected 报错只是表象（加上该 flag 后仍落到 `RichMessageMedia`）。

## 5. 失效条件

任一变化都要重编探针 + 重跑 lane + 重新落快照：
- `td/telegram/StickerFormat.{h,cpp}`（四个枚举值、mime / 扩展名字面量、`get_max_sticker_file_size` 的三行常量、打印串）或 `PhotoFormat` / `StickerType` 的枚举序；
- `td/telegram/UserPrivacySetting.{h,cpp}`（`Type` 枚举序、四张映射表任一行、`get_user_privacy_setting` 的错误文案）或 `td_api.tl` / `telegram_api.tl` 里 `userPrivacySetting*` / `privacyKey*` / `inputPrivacyKey*` 的定义行；

- **基座漂移**：判定基座不是 `1b9efe84d`（或 oracle md5 变）⇒ 本文件整体作废，按新 hash 另起一份；
- `td/telegram/Usernames.{h,cpp}`（构造分类、六个改值操作、`check_validness`、打印格式任一处）；
- `td/telegram/MessageId.{h,cpp}` 或 `ServerMessageId`/`ScheduledServerMessageId` 的区间常量；
- `td/telegram/DialogId.{h,cpp}` 或 `UserId`/`ChatId`/`ChannelId`/`SecretChatId` 的 MAX/MIN 常量；
- `td/telegram/ForumTopicId.h` / `SavedMessagesTopicId.{h,cpp}`（含 `HIDDEN_AUTHOR_DIALOG_ID` 常量）；
- `telegram_api::username` 的字段集或其 booleans 的含义；
- `tdutils` 的 `check_utf8` 或 `StringBuilder` 的 vector 打印格式；
- oracle 重建（`libtdcore.a` / `libtdapi.a` 换构建）。
- `td/telegram/TopDialogCategory.{h,cpp}` / `NotificationGroupType.{h,cpp}`（映射表或 `Size` 常量）；
- `td/telegram/DialogPhoto.{h,cpp}` 的纯函数，或 `td/telegram/PhotoSize.cpp` 的 `get_minithumbnail_size` / `need_update_dialog_photo_minithumbnail`；
- `td/telegram/files/FileManager.h` 的 `final` 修饰（去掉即让 `dialog_photo` 的 blocked 半边重新可判）或 `FileManager.cpp` 构造器里的 `G()` 依赖。
- `td/telegram/FormattedDate.{h,cpp}`（六个 `DateFlags` 常量、两条解析路径的 `if/else` 差异、`get_date_time_formatting_type_object` 的五分支）或 `telegram_api.tl` 的 `messageEntityFormattedDate` / `textDate` 字段序。
- `td/telegram/ReactionType.{h,cpp}`（四种编码、`#`/`$` 防伪、`operator<` 的 paid 特判、两个 hash）或 `rust/src/md5.rs`（`get_md5_string_hash` 的大端拼法）；