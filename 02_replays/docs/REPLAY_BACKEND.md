# 录像接入后端（2026-11-18）

已接入 **SoloStone C# Bridge 的只读录像分支**，与对局共用后端可执行程序及主要棋盘状态字段。没有新增图形界面，没有自动操作盒子。

## 数据路径

盒子已转换的本地 HSAR → `hsbox_batch.py` 的事件及原始包 → `replay_import.py` → `local/replays/<ID>.ssr.json` → C# `ReplayTimeline` → 后端状态。

格式 `solostone-observed-replay`，version 2（保留 v1 读取兼容）：

- 源文件哈希、客户端版本、原始名称和解析版本。
- 录像记录的主卡组、逐卡目录/引擎兼容情况、卡牌展示定义。
- 按原顺序编号的 create/show/hide/change entity、tag change、效果块等事件；每条保留完整解码前字段，未知事件不会静默丢弃。
- `observedStatePlayback=true`；`rulesResimulation=false`、`continueMatch=false`。

读取时不运行战吼/亡语等规则，而是应用录像已经记录的结果，避免效果被执行两遍或随机结果重抽。公开身份只在该时间点揭示后使用，向后跳转会重建观察状态，不从最终卡名倒灌起手信息。人物名字保留在 source.reportedNames，尚未独立验证名字与座位顺序，因此席位暂显示玩家 1/2。

## 本地接口

- `GET /api/replays`：已导入录像列表。
- `POST /api/replays/import`，`{"replayId":"5ed9a99c71ed760c335c39d2ebb8ec20"}`：转换已有本地解封装缓存；不下载、不启动盒子。输出兼容报告。
- `POST /api/replays/state`，同上，可加 `"eventIndex":75`：读取指定事件后的状态，省略索引读取末尾。返回 players、hero、hand、field、mana、turn、result 等字段和 observedEntities 原始标签。
- 直接 Bridge JSONL：`replay_load`（replayId，可选 eventIndex）、`replay_seek`（eventIndex）、`state`。同进程可前后跳转。录像分支拒绝 act/save/clone，显式 new/load 才切回普通对局。

CLI（在本目录）：

```powershell
..\.venv\Scripts\python.exe replay_import.py 5ed9a99c71ed760c335c39d2ebb8ec20
```

可用 `--cache <已转换缓存目录>`；默认使用项目保留的 source.hsar。只接受 32 位十六进制 ID，不接受任意服务端路径。文件限 64 MiB，事件数限 20 万条。HTTP 状态读取每次使用短生命周期 Bridge，不保留后台等待进程。

## 样本结果与限制

- 你的样本：11208 条 PowerHistory，加 106 条控制消息共 11314 条时间线事件，记录主卡组 30 张、17 种卡，修复活动目录后这些主卡组牌均可用于当前标准对局。
- C# 后端读取终局：全局 TURN=23；萨满 WON、剩 10 血；潜行者 LOST、剩 14 血；效果块栈归零。前后跳转还原的完整实体标签一致；录像禁止 act/save/clone 的检查通过。HTTP 导入、支持目录、读取终局通过。没有跑全卡或好友房间回归。
- 原 180 条事件已确认并接入：87 对特效段、6 次洗牌。另解析 17 条候选、28 条选择结果消息（17 个唯一选择）、61 份选项列表。详见 REPLAY_EVENTS_1118.md；仍不代表内部规则状态全部恢复。
- 其他消息包仍存于 packets.jsonl；当前状态重建使用 PowerHistory 和候选/选择结果/选项消息；没有完整 SendOption 输入和玩家名座位映射。
- 录像中的皮肤、专用附魔、宠物、不同外观的衍生物 ID 有一部分不存在于引擎卡库。状态读取使用本地卡库及录像标签，原 ID 不被丢弃；这不等于这些原生实体能直接实例化为游戏对象。具体见 backend-compatibility.json。
- 没有完整对方隐藏信息、官方 RNG、所有内部触发器和附魔执行上下文，**不能将该文件当作 Game.SaveSnapshot，也未开放从录像断点接着打**。
- 复用：现有 HSBox wire 解析器、Python 卡库、SoloStone Bridge 传输。新增：版本化观察事件格式、只读 C# 状态重建/跳转、兼容报告和本地 API。没有重新实现一次游戏规则结算。
