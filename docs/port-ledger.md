# Port ledger — TDLib 的 C++ 定义与已判面

> **由 `python tools/port_ledger.py build` 生成，不要手改。** `--check` 在门禁里重算一遍并与本文逐行比对。

口径：分母是 `td/`、`tddb/`、`tdutils/` 下 `.cpp` 里的**函数定义**（去掉 `auto/` 与 vendored `sqlite/`；头文件里的 inline 定义不计）。「已判」= 所在 `.cpp` 被 facts/coverage/tools 引用，**且**函数名在同一批文本里以整词出现——这是**上界**，名字撞车（`get`、`is_valid`）会误算。

## 总量

| 项 | 值 |
|---|---|
| 文件 | 507 |
| 函数定义 | 11484 |
| 已判（上界） | 578（5.0%） |
| 定义行数 | 221495 |
| 已判定义行数（上界） | 11468（5.2%） |

## 已判过的文件

| 文件 | 定义 | 已判 | 占比 |
|---|---:|---:|---:|
| `td/telegram/MessageEntity.cpp` | 105 | 41 | 39.0% |
| `td/telegram/NotificationManager.cpp` | 98 | 3 | 3.1% |
| `td/telegram/TonWalletManager.cpp` | 96 | 2 | 2.1% |
| `td/telegram/LanguagePackManager.cpp` | 68 | 5 | 7.4% |
| `td/mtproto/SessionConnection.cpp` | 54 | 10 | 18.5% |
| `td/telegram/net/ConnectionCreator.cpp` | 53 | 5 | 9.4% |
| `td/telegram/ThemeManager.cpp` | 52 | 4 | 7.7% |
| `td/telegram/Td.cpp` | 45 | 10 | 22.2% |
| `tdutils/td/utils/crypto.cpp` | 44 | 27 | 61.4% |
| `td/telegram/SecureStorage.cpp` | 40 | 35 | 87.5% |
| `td/telegram/DialogFilter.cpp` | 37 | 10 | 27.0% |
| `td/telegram/TdDb.cpp` | 32 | 9 | 28.1% |
| `td/telegram/SynchronousRequests.cpp` | 31 | 0 | 0.0% |
| `tdutils/td/utils/port/path.cpp` | 30 | 11 | 36.7% |
| `td/telegram/OptionManager.cpp` | 27 | 1 | 3.7% |
| `tdutils/td/utils/JsonBuilder.cpp` | 23 | 3 | 13.0% |
| `tddb/td/db/binlog/Binlog.cpp` | 22 | 15 | 68.2% |
| `td/telegram/CountryInfoManager.cpp` | 20 | 3 | 15.0% |
| `td/telegram/misc.cpp` | 20 | 19 | 95.0% |
| `tdutils/td/utils/misc.cpp` | 20 | 10 | 50.0% |
| `td/mtproto/DhHandshake.cpp` | 16 | 2 | 12.5% |
| `td/telegram/MessageQuote.cpp` | 16 | 6 | 37.5% |
| `td/telegram/PhotoSize.cpp` | 16 | 1 | 6.2% |
| `td/telegram/DialogPhoto.cpp` | 15 | 14 | 93.3% |
| `tdutils/td/utils/base64.cpp` | 15 | 12 | 80.0% |
| `td/mtproto/Handshake.cpp` | 13 | 5 | 38.5% |
| `td/mtproto/Transport.cpp` | 13 | 2 | 15.4% |
| `td/telegram/JsonValue.cpp` | 13 | 11 | 84.6% |
| `td/telegram/NotificationSound.cpp` | 13 | 13 | 100.0% |
| `td/telegram/Usernames.cpp` | 13 | 13 | 100.0% |
| `tdutils/td/utils/Hints.cpp` | 13 | 11 | 84.6% |
| `td/mtproto/AuthData.cpp` | 12 | 11 | 91.7% |
| `tdutils/td/utils/utf8.cpp` | 12 | 7 | 58.3% |
| `td/telegram/Dependencies.cpp` | 11 | 10 | 90.9% |
| `td/telegram/net/Proxy.cpp` | 11 | 5 | 45.5% |
| `tdutils/td/utils/FileLog.cpp` | 11 | 2 | 18.2% |
| `td/mtproto/TcpTransport.cpp` | 10 | 5 | 50.0% |
| `td/telegram/StickerFormat.cpp` | 10 | 10 | 100.0% |
| `td/telegram/AiComposeTone.cpp` | 9 | 9 | 100.0% |
| `td/telegram/InputDialogId.cpp` | 9 | 9 | 100.0% |
| `td/telegram/Logging.cpp` | 9 | 0 | 0.0% |
| `td/telegram/PhotoSizeSource.cpp` | 9 | 7 | 77.8% |
| `td/telegram/ToDoList.cpp` | 9 | 3 | 33.3% |
| `tddb/td/db/SqliteKeyValue.cpp` | 9 | 9 | 100.0% |
| `tdutils/td/utils/emoji.cpp` | 9 | 8 | 88.9% |
| `td/telegram/ClientJson.cpp` | 8 | 5 | 62.5% |
| `td/telegram/FormattedDate.cpp` | 8 | 8 | 100.0% |
| `td/telegram/GroupCallMessageLimit.cpp` | 8 | 8 | 100.0% |
| `td/telegram/net/PublicRsaKeySharedCdn.cpp` | 8 | 7 | 87.5% |
| `tdutils/td/utils/filesystem.cpp` | 8 | 3 | 37.5% |
| `td/mtproto/RSA.cpp` | 7 | 7 | 100.0% |
| `td/telegram/BusinessRecipients.cpp` | 7 | 7 | 100.0% |
| `td/telegram/EmojiGroup.cpp` | 7 | 6 | 85.7% |
| `td/telegram/ToDoItem.cpp` | 7 | 6 | 85.7% |
| `td/telegram/MediaAreaCoordinates.cpp` | 6 | 5 | 83.3% |
| `td/telegram/Birthdate.cpp` | 5 | 5 | 100.0% |
| `td/telegram/BusinessBotRights.cpp` | 5 | 5 | 100.0% |
| `td/telegram/BusinessGreetingMessage.cpp` | 5 | 5 | 100.0% |
| `td/telegram/ChatTheme.cpp` | 5 | 5 | 100.0% |
| `td/telegram/DisallowedGiftsSettings.cpp` | 5 | 5 | 100.0% |
| `td/telegram/UserPrivacySetting.cpp` | 5 | 5 | 100.0% |
| `td/telegram/td_json_client.cpp` | 5 | 5 | 100.0% |
| `tdutils/td/utils/tl_parsers.cpp` | 5 | 3 | 60.0% |
| `td/mtproto/TlsInit.cpp` | 4 | 1 | 25.0% |
| `td/telegram/BotVerification.cpp` | 4 | 4 | 100.0% |
| `td/telegram/BusinessChatLink.cpp` | 4 | 4 | 100.0% |
| `td/telegram/BusinessConnectedBot.cpp` | 4 | 2 | 50.0% |
| `td/telegram/FactCheck.cpp` | 4 | 4 | 100.0% |
| `td/telegram/NotificationGroupType.cpp` | 4 | 4 | 100.0% |
| `td/telegram/TopDialogCategory.cpp` | 4 | 4 | 100.0% |
| `tdutils/td/utils/PathView.cpp` | 4 | 4 | 100.0% |
| `tdutils/td/utils/unicode.cpp` | 4 | 4 | 100.0% |
| `td/mtproto/KDF.cpp` | 3 | 2 | 66.7% |
| `td/mtproto/ProxySecret.cpp` | 3 | 3 | 100.0% |
| `td/telegram/Dimensions.cpp` | 3 | 2 | 66.7% |
| `td/telegram/ForumTopicIcon.cpp` | 3 | 3 | 100.0% |
| `td/telegram/StickerType.cpp` | 3 | 3 | 100.0% |
| `td/telegram/logevent/LogEventHelper.cpp` | 3 | 0 | 0.0% |
| `td/telegram/net/PublicRsaKeySharedMain.cpp` | 3 | 3 | 100.0% |
| `tdutils/td/utils/StringBuilder.cpp` | 3 | 2 | 66.7% |
| `td/telegram/ActiveStoryState.cpp` | 2 | 2 | 100.0% |
| `td/telegram/ConnectionState.cpp` | 2 | 2 | 100.0% |
| `td/telegram/MessageSearchFilter.cpp` | 2 | 2 | 100.0% |
| `td/telegram/Outline.cpp` | 2 | 2 | 100.0% |
| `td/telegram/Passkey.cpp` | 2 | 2 | 100.0% |
| `td/telegram/TonAmount.cpp` | 2 | 2 | 100.0% |
| `td/telegram/WebAppOpenParameters.cpp` | 2 | 2 | 100.0% |
| `tddb/td/db/binlog/detail/BinlogEventsProcessor.cpp` | 2 | 1 | 50.0% |
| `tdutils/td/utils/translit.cpp` | 2 | 1 | 50.0% |
| `td/telegram/ReactionListType.cpp` | 1 | 1 | 100.0% |
| `td/telegram/ReferralProgramSortOrder.cpp` | 1 | 1 | 100.0% |
| `td/telegram/VerificationStatus.cpp` | 1 | 1 | 100.0% |
| `td/telegram/net/MtprotoHeader.cpp` | 1 | 0 | 0.0% |
| `tddb/td/db/SqliteKeyValueAsync.cpp` | 1 | 1 | 100.0% |
| `tdutils/td/utils/SharedSlice.cpp` | 1 | 1 | 100.0% |

## 未判的文件（按定义数从多到少，纯面加 ☆）

| 文件 | 定义 | 纯面 |
|---|---:|---|
| `td/telegram/Requests.cpp` | 1127 |  |
| `td/telegram/MessagesManager.cpp` | 1006 |  |
| `td/telegram/UserManager.cpp` | 393 |  |
| `td/telegram/ChatManager.cpp` | 367 |  |
| `td/telegram/StickersManager.cpp` | 338 |  |
| `td/telegram/UpdatesManager.cpp` | 287 |  |
| `td/telegram/files/FileManager.cpp` | 247 |  |
| `td/telegram/GroupCallManager.cpp` | 224 |  |
| `td/telegram/StoryManager.cpp` | 222 |  |
| `td/telegram/MessageContent.cpp` | 159 |  |
| `td/telegram/MessageQueryManager.cpp` | 137 |  |
| `td/telegram/DialogManager.cpp` | 136 |  |
| `td/telegram/SecretChatActor.cpp` | 110 |  |
| `td/telegram/QuickReplyManager.cpp` | 106 |  |
| `td/telegram/SavedMessagesManager.cpp` | 97 |  |
| `td/telegram/LinkManager.cpp` | 92 |  |
| `td/telegram/CommunityManager.cpp` | 90 |  |
| `td/telegram/DialogParticipantManager.cpp` | 89 |  |
| `td/telegram/StarGiftManager.cpp` | 87 |  |
| `td/telegram/PollManager.cpp` | 79 |  |
| `td/telegram/DialogFilterManager.cpp` | 78 |  |
| `td/telegram/NotificationSettingsManager.cpp` | 77 |  |
| `td/telegram/AuthManager.cpp` | 74 |  |
| `td/telegram/WebPagesManager.cpp` | 69 |  |
| `td/telegram/ForumTopicManager.cpp` | 68 |  |
| `td/telegram/SecureValue.cpp` | 67 |  |
| `td/telegram/net/Session.cpp` | 64 |  |
| `td/telegram/ReactionManager.cpp` | 63 |  |
| `td/generate/tl_writer_java.cpp` | 56 | ☆ |
| `td/telegram/PasswordManager.cpp` | 56 |  |
| `td/telegram/CallActor.cpp` | 55 |  |
| `td/telegram/AccountManager.cpp` | 54 |  |
| `td/telegram/BusinessConnectionManager.cpp` | 53 |  |
| `td/telegram/BackgroundManager.cpp` | 52 |  |
| `td/telegram/SecureManager.cpp` | 50 |  |
| `td/telegram/net/WebProxyManager.cpp` | 50 |  |
| `td/telegram/InlineQueriesManager.cpp` | 47 |  |
| `td/telegram/StarManager.cpp` | 47 |  |
| `td/telegram/FileReferenceManager.cpp` | 46 |  |
| `td/telegram/MessageReaction.cpp` | 46 |  |
| `td/generate/tl_writer_hpp.cpp` | 44 | ☆ |
| `td/telegram/BotInfoManager.cpp` | 43 |  |
| `td/telegram/Global.cpp` | 42 |  |
| `td/generate/tl_writer_cpp.cpp` | 41 |  |
| `td/generate/tl_writer_jni_cpp.cpp` | 41 | ☆ |
| `td/telegram/TranscriptionManager.cpp` | 41 |  |
| `td/telegram/TranslationManager.cpp` | 41 |  |
| `td/telegram/AnimationsManager.cpp` | 40 |  |
| `td/telegram/DialogParticipant.cpp` | 40 |  |
| `tdutils/td/utils/port/IPAddress.cpp` | 40 |  |
| `td/telegram/files/PartsManager.cpp` | 38 | ☆ |
| `td/telegram/WelcomeMessageManager.cpp` | 37 |  |
| `td/generate/tl_writer_h.cpp` | 36 | ☆ |
| `td/telegram/ConfigManager.cpp` | 34 |  |
| `td/telegram/StatisticsManager.cpp` | 33 |  |
| `tdutils/td/utils/BigNum.cpp` | 32 | ☆ |
| `td/telegram/SecretChatsManager.cpp` | 31 |  |
| `td/telegram/StorageManager.cpp` | 31 |  |
| `td/telegram/SponsoredMessageManager.cpp` | 30 |  |
| `td/telegram/Premium.cpp` | 28 |  |
| `td/telegram/TopDialogManager.cpp` | 27 |  |
| `td/generate/tl_writer_td.cpp` | 26 | ☆ |
| `td/telegram/CallManager.cpp` | 26 |  |
| `td/telegram/files/FileDownloader.cpp` | 26 |  |
| `td/tl/tl_jni_object.cpp` | 26 | ☆ |
| `td/telegram/AudiosManager.cpp` | 25 |  |
| `td/telegram/DialogAction.cpp` | 25 |  |
| `td/telegram/DialogInviteLinkManager.cpp` | 25 |  |
| `td/telegram/RichMessage.cpp` | 25 | ☆ |
| `td/telegram/RichText.cpp` | 25 |  |
| `td/telegram/WebPageBlock.cpp` | 24 |  |
| `tddb/td/db/SqliteDb.cpp` | 23 |  |
| `td/telegram/ChannelRecommendationManager.cpp` | 22 |  |
| `td/telegram/EmojiStatus.cpp` | 22 |  |
| `td/telegram/OrderedMessage.cpp` | 22 | ☆ |
| `td/telegram/Payments.cpp` | 22 |  |
| `tdutils/td/utils/buffer.cpp` | 22 | ☆ |
| `td/telegram/AttachMenuManager.cpp` | 21 |  |
| `td/telegram/DialogId.cpp` | 21 | ☆ |
| `td/telegram/InputInvoice.cpp` | 21 | ☆ |
| … 另有 332 个 | | |

未判文件共 412 个；已判文件 95 个。
