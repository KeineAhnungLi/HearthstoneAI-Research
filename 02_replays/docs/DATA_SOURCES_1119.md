# 其他训练数据来源调研 · 2026-11-19

后续实测更新：同日已取得 6 份近期标准贼萨 HSReplay XML 和 1 份较旧 Firestone XML，并接通新增清洗入口。303 条可用决策、6 条换牌；具体自动化边界和隔离情况见 `PUBLIC_REPLAYS_1119.md`。以下为最初调研记录，Firestone 的单次 403 结论不代表最新状态。

目标是标准模式、玩家决策时可见的 context、合法动作与实际选择；卡组代码、胜率统计、录像视频都不等价于这种逐步样本。本次只查询公开资料和少量样本，没有批量抓取、登录新账号、联系其他玩家或改动训练数据。

| 来源 | 核实到的能力 | 当前结论 |
|---|---|---|
| 玩家导出的 Power.log | HearthSim 的 python-hslog 支持 Choices、SendChoices、ChosenEntities、Options 等事件 | 最值得新增的结构化入口；需检查实际日志是否完整，转换进现有事件流。可接玩家愿意提供的历史日志及后续持续采集 |
| Firestone 回放链接 | 官方开源网页播放器按 reviewId 获取元数据，再用 replayKey 加载 XML 或 ZIP；同时取得 playerDecklist | 已确认架构；公开样本元数据读取成功，XML 返回 403，本次没有打通可下载的完整公开回放 |
| HSReplay 账号回放 | 官方 API 文档说明账号授权后可访问账号级资料，包括最近回放；HSReplay XML 有公开规范 | 可作为用户和志愿玩家的第二个来源，需要验证当前授权与原始文件取得方式；不是全站数据库开放下载接口 |
| HSGuru / Meta Legend | 前者有回放入口，后者定位是传说玩家回放索引，源码有 XML 与回放元数据导入逻辑 | 适合发现高手共享的链接；不能由此断言所有数据当前可批量下载。本次 HSGuru /replays 返回 403；Meta Legend 首页可读，但没有核实当前标准回放量 |
| OpenHearthstone 数据集 | 数据卡写明 57 局、Silverfish 指导的 PvE，平均约 30 动作/局；样本路径包含 2023 年日期 | 可参考格式或验证导入；不是要找的当前标准模式真人大样本 |
| HearthSim hsreplay-test-data | 仓库提供测试日志，标为 CC0；含 hslog-tests、same_game_both_sides 等目录 | 可帮助适配日志和区分双方视角，不作为当前卡组高手行为的大规模来源 |
| SoloStone 本地模拟 | 我们已有引擎及四层接口，可以生成合法决策局面与动作结果 | 可补指定起手组合、进行搜索或后续强化学习；需要可靠的教师/评价方法，生成局面本身不自动产生优质行为标签 |
| 玩家视频 / 主播录像 | 屏幕包含部分手牌、实际操作和解说 | 适合人工标注起手与策略例外；全局面自动还原成本高，隐藏状态、附魔和时点会缺失，暂列后面 |

## 实测 Firestone 样本

样本来自用户主动公开分享的链接：

https://www.reddit.com/r/hearthstone/comments/1w476or/my_biggest_defeat/

回放 ID：`1c614673-f5bd-4a4d-8044-a73b528df798`。

依据官方播放器源码读取其使用的元数据入口：成功返回对象，包含 `playerDecklist`、`gameFormat`、`buildNumber`、`creationDate`、`replayKey` 等字段；随后按源码读取 `xml.firestoneapp.com` 的对应文件，返回 HTTP 403。没有尝试绕过限制，没有枚举 ID，也没有把该样本加入训练。单个样本失败不能推断所有 Firestone 回放均不可下载，也不能将元数据成功宣称为完整回放解析成功。

官方源码：
https://github.com/Zero-to-Heroes/firestone/blob/master/apps/coliseum/src/app/coliseum-app.component.ts

## 推荐落地顺序

1. 新增 **Power.log / HSReplay XML / Firestone 链接**三个接入方向，共用现有标准筛选、80% 卡组族归类与样本导出。优先原始日志，其次验证来源允许导出的完整回放；保留原始事件，不把网页展示摘要误当完整数据。
2. 数据量优先从多位玩家提供的历史日志和回放列表获得。可以收集不同水平及胜负对局，并保留来源/水平标签；避免只收精彩获胜局，造成策略偏差。数据可以先离线打包，不必把现有训练服务部署到公网。
3. 官方文档所说的 Firestone“完整游戏历史导出”不应直接理解成每局完整事件 XML；先核实导出字段，再沿回放 ID 取可访问内容。HSReplay 账号接口也不应描述为全站回放下载接口。
4. 每批首先核对卡池/客户端版本、标准模式、记录者视角、起手候选、选择事件、实际动作和候选完整性，随后按源录像去重。旧版本、其他模式、缺合法候选的样本单独标记，不能直接混入当前标准训练。
5. 换牌优先从真人数据补「伺机待发＋异教地图」、弑君者留换例外、艾雅/荷官搭配等欠覆盖组合。人工策略说明和引擎搜索标签可以辅助，但应与真人录像标签分开记录来源。

## 解析注意点

python-hslog 的默认 EntityTreeExporter 忽略 Choices、Options 和 MetaData。接入时必须处理完整 PacketTree 的这些事件，不能只用默认导出的最终实体树，否则会丢失合法动作和选择证据。观察者只能使用当时可见信息；网页最终显示出的对手牌库或后来揭示的牌，不能回填到早先的 context。

## 核实来源

- Power.log 解析器及支持的事件：https://github.com/HearthSim/python-hslog
- HSReplay XML 规范：https://hearthsim.info/hsreplay/
- HSReplay 第三方账号 API 说明：https://github.com/HearthSim/hsreplaynet-api-docs
- Firestone 回放功能：https://github.com/Zero-to-Heroes/firestone/wiki/Firestone-features
- Firestone 游戏历史导出更新记录：https://github.com/Zero-to-Heroes/firestone/releases
- HSGuru HDT 插件与玩家回放接入：https://api.hsguru.com/hdt-plugin
- Meta Legend：https://metalegend.com/ ，源码：https://github.com/linrock/meta-legend
- OpenHearthstone：https://huggingface.co/datasets/BXYMartin/OpenHearthstone
- 测试日志：https://github.com/HearthSim/hsreplay-test-data
- 旧 Collect-o-Bot 线索：https://hearthstoneai.github.io/ressources.html ，所链页面本次返回 502，未列为已验证可用数据源。
