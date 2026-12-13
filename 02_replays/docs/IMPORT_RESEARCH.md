# 卡组代码与第三方回放导入研究

后续状态：2026-11-18 卡组导入/导出与两种附属选择已实现，当前说明见 DECK_IMPORT.md（历史路径 `DECK_IMPORT.md`）。盒子已收到真实录像码，已验证普通权限盒子无须启动炉石即可生成可读缓存，并已批量提取消息帧和部分语义的历史事件，见 HSBOX_REPLAY.md（历史路径 `HSBOX_REPLAY.md`）。下文保留实施前研究记录；火石仍待真实样本。

日期：2026-11-18。范围：本地代码、上游公开源码和格式核对；未接入产品页面、未部署、未操作客户端。用户明确要求卡组代码和回放都研究。

## 结论

1. 炉石原生卡组代码与火石的 deckstring 可共用解码层。现有 Python 环境已有 hearthstone 9.22.0，无需重写二进制解码器。
2. 盒子复制的内容若为原生 deckstring，走同一入口；其分享页 URL、专有短码与录像码不得直接当成 deckstring。目前没有用户样本，不宣称全部盒子格式已验证。
3. 火石回放的获取和解析路线已从公开源码定位，尚未拿真实分享链接完成端到端下载。盒子录像的当前格式和下载接口尚未确认。
4. 回放播放和恢复成可继续操作的 SoloStone 对局是不同能力。应先做按记录播放，再做完整性判断和可重建局面的转换。

## 已核对的本地入口

- `../web/deck-builder.js` 只接受 JSON.parse 的 `{heroClass,cards}`，导出也是 JSON。
- `../decks.py` 只保留 heroClass/cards，严格校验 30 张、职业、复制数、符文与本地标准资格。没有附属选择字段。
- `../catalog.py` / `../data/catalog.sqlite` 已有 dbfId 和内部卡牌 ID 对照。应按 ID 映射，不能用中英文名称硬匹配。
- `backend.py` 与 `Bridge/EngineProtocol.cs` 只传主卡组。
- `.research/SoloStone/sim/HsSim/Simulation.cs` 的 DeckSpec 没有显式附属选择；Sideboards() 当前会按卡牌 ID 排序自动取默认项！这不是导入时可接受的行为，必须改成显式透传并校验，禁止悄悄替换用户选择。
- 引擎 `Actions/DeckbuildingRules.cs` 已支持指挥官碧阿崔克丝 JAIL_397 的 1 张构筑选择和下水道之王 JAIL_831 的 3 张私藏野兽。可复用其绑定/校验框架；额外内容仍应按各卡原规则处理，不由编码层擅自扩大组牌权限。

## 卡组导入设计

路径：输入文本 → 提取代码/JSON → 开源解码 → dbfId 映射 → 构筑合法性校验 → 预览 → 保存为组牌草稿。

- 接受裸代码、带标题和 `#` 卡表的整段复制文本，兼容已有 JSON。
- 官方分享 URL 的 deckCode 参数可离线提取；其他平台分享页需独立适配，不能随意请求用户输入的任意地址。
- 模型保存 format、heroClass、原英雄 dbfId、主卡列表、sideboards（所有者卡牌→所选卡牌）、原始代码与来源。皮肤映射到职业，不能误把可打出的英雄牌当成初始英雄。
- 把“解码成功”和“允许开局”分开；清楚显示未知 dbfId、非本地标准卡、琥珀守卫、职业/符文冲突、张数和附属选择错误。未知内容不得静默丢弃。
- 标准环境是本项目固定快照，不自动等同于今天正式服。代码标记 Standard 也必须逐卡核对。
- 新旧 CORE/原版印刷映射要有可追踪的映射表；不能只因名称相同就替换。超出普通 30 张和特殊构筑需单独规则，不粗暴截断。
- 保留 sideboard 三元组（卡牌 dbfId、数量、所有者 dbfId），解码支持并不代表所有特殊构筑已接入后端。编码器未识别的尾部数据必须报告，不能静默忽略。
- 增加原生代码导出，供用户贴回官方客户端/记牌器；兼容结果需用真实样本确认。

本轮仅做两个结构探针：本地法师预设 30 张的编码→解码往返一致；带附属选择三元组的往返一致。第二个是结构测试，不是合法构筑测试，也不是火石/盒子实际复制粘贴实测。

## 火石回放

已定位公开源码：

- 分享按钮生成 `https://replays.firestoneapp.com/?reviewId=...`。
- `game-replay.component.ts` 使用 reviewId 请求元数据，再取 replayKey；请求 `https://xml.firestoneapp.com/` 下对应 XML 或 ZIP。
- `replay-upload.service.ts` 将 `replay.xml` 放入 ZIP。这里仅阅读数据路径，没有调用上传接口。
- 回放元数据含 buildNumber、模式、职业/英雄、卡组代码等；源码使用 replay-parser、hs-replay-xml-parser 与 Coliseum 展示层。

建议先实现公开分享链接与本地 XML/ZIP 输入；下载后保留原文件，转换为我们自己的实体、区域、标签变化和回合时间线。缓存到本地后可离线观看，首次由链接获取仍需要联网。

公开源码可用于参考协议。本轮未确认 Firestone 仓库整体代码授权，不能直接宣称其全部播放器代码可原样复制；优先复用许可明确的解码库/格式，按需单独检查解析器包许可证。

## 炉石盒子回放

网易官方旧功能页确认存在图文战斗回放与分享，但不能据此推断当前录像分享码的底层格式。当前官网入口访问失败；公开搜索未找到足以确认现代格式的规范或源码。本机卸载注册表中找到 HDT 和 Firestone，未找到盒子；未据此断言电脑上绝对没有便携版或其他安装。

待真实录像码/链接：先确认是本地完整数据、平台记录 ID，还是受权限控制的远程文件；再检查其实际内容是 XML、JSON、原生网络消息或其他压缩格式。优先兼容正式导出/用户提供的本地录像文件。不将其假定为 Firestone XML，不把过时图文回放等同于当前客户端内录像。

## 回放与续玩边界

- 播放：以原记录的状态更新为准，不让 SoloStone 重新随机一次；支持播放、暂停、逐步、跳回合，复用现有棋盘投影。
- 隐藏牌：未知就是未知；后续揭示可用于复盘，但需要区分“当时视角”和“完整复盘视角”。
- 规则比较：只在信息充分时抽取小场景，将记录结果与引擎结果对照；不能把日志播放成功当成引擎全规则通过。
- 续玩：需要牌库/手牌/奥秘、附魔、历史计数、构筑附属选择、规则版本等完整语义。客户端记录可能没有全部隐藏信息，也不等于服务器随机状态。信息缺失时只能提供明确标注的假设局面，不承诺原局无损续玩。
- SoloStone 的 schema 2/3 GameRecord、当前动作检查点存档、外部回放 XML 是三种不同结构，不能直接互换。

## 建议实施顺序

1. 统一卡组导入/导出，补附属选择从页面到引擎的完整传递。
2. 火石真实样本下载和 XML/ZIP 时间线播放器，接现有棋盘。
3. 根据盒子真实样本补它自己的取件/解码适配器，共用时间线层。
4. 再做可重建局面标记、规则差异比较和限定条件下的续玩。

已向用户请求火石与盒子各一份标准对战回放分享链接/代码。没有样本的项目继续标为“已定位源码”或“待确认”，不标为已支持。

## 直接来源

- [HearthSim deckstring 规范](https://hearthsim.info/docs/deckstrings/)
- [Python 解码器与 sideboard 实现](https://github.com/HearthSim/python-hearthstone/blob/master/hearthstone/deckstrings.py)，[MIT 许可](https://github.com/HearthSim/python-hearthstone/blob/master/LICENSE)
- [火石卡组复制实现](https://github.com/Zero-to-Heroes/firestone/blob/master/libs/shared/common/view/src/lib/components/deck/copy-deckstring.component.ts)
- [火石卡组导入实现](https://github.com/Zero-to-Heroes/firestone/blob/master/libs/legacy/feature-shell/src/lib/js/components/decktracker/import-deckstring.component.ts)
- [火石分享链接](https://github.com/Zero-to-Heroes/firestone/blob/master/libs/stats/common/src/lib/components/watch-replay-button.component.ts)
- [火石回放加载](https://github.com/Zero-to-Heroes/firestone/blob/master/libs/legacy/feature-shell/src/lib/js/components/replays/game-replay.component.ts)
- [火石回放打包](https://github.com/Zero-to-Heroes/firestone/blob/master/libs/app/common/src/lib/services/replay-upload.service.ts)
- [火石回放元数据](https://github.com/Zero-to-Heroes/firestone/blob/master/libs/stats/services/src/lib/services/replay-metadata-bulder.service.ts)
- [HSReplay XML 格式](https://github.com/HearthSim/hsreplay-xml)，[游戏状态协议及隐藏信息说明](https://hearthsim.info/docs/gamestate-protocol/)
- [网易盒子官方旧功能页](https://hs.gameyw.netease.com/static/html/ls_info_mini.html)（仅确认功能存在，不作为当前编码规范）
