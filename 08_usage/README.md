# 拿到仓库的第一天

**12 月 16 日更新**　换设备继续五套牌 PPO 请先看[新操作单](../03_models/ppo-1216/HANDOFF.md)，本页旧版 cli.py 用于历史快照。

想先看实战，可以从默认分支[下载单文件棋盘播放器](../07_evaluation/swiss/board/README.md)。直接用浏览器打开即可，播放器不依赖下文的运行环境。

## 1. 环境

已实测环境为 Windows x64、CPython 3.13.7、.NET 10.0.5、PyTorch 2.15.0 CPU。建议用较短的本地路径。保留根目录结构，命令都在仓库根目录执行。用 `git switch -c my-experiment` 离开只读的标签检出状态。若系统同时有多版 Python，先用 `py -3.13 -m venv .venv`。

从 [仓库入口](../README.md) 安装后，在 PowerShell 中把解释器记作 `$py`。这里不需要激活脚本、管理员权限或游戏安装目录。

~~~powershell
$py = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $py cli.py doctor --all
& $py cli.py list
& $py cli.py list --all
& $py cli.py replay
~~~

预期 116 份权重文件、140 个配置和 39 套牌表。首局示例 `64131401-0.json` 应重现全部 83 步。doctor 会加载权重和工具，校验参数量并让模拟器实际开局。重放检查会逐步比对动作、目标、可见状态摘要和胜负。`python -O` 会关闭关键断言，不可用于本项目。原始 .NET 构建与核对见[源码说明](../01_engine/README.md)。

## 2. 两个 AI 对打

~~~powershell
& $py cli.py duel --a dh --b blood-dk --games 2 --seed 7271415
& $py cli.py duel --a dr-druid-planner --b mage --games 4 --seed 721001
& $py cli.py duel --a dh-v6-refit-fixed --b dh-ppo-b-20032 --games 20
~~~

`--games` 按局计数。两局一组，偶数局用同种子换座，然后种子加一。奇数局最后一局不成对。输出目录形如 `.work/duel-日期-时间-随机后缀`，每局有 seed、order、first、winner、steps 和 trace。部分卡牌会强制决定先后手，判断实际先手看 first。

| 快捷名 | 对应牌组 |
|---|---|
| dh 或 dh-v6-fixed | 寻罪克瞎 V6 重训固定 |
| blood-dk | 血 DK 留牌辅助 |
| druid | 克苏恩德跨回合规划 |
| mage | 直伤法 m24 |
| shaman | 随从萨绑定通用策略 |
| spell-shaman | 法术萨 |
| rogue | 硬币贼 R1 |

## 3. 人机与录像

~~~powershell
& $py cli.py play --deck M --opponent dh --seat 1 --seed 7271414
& $py cli.py agent --deck M --seat 0
& $py cli.py audit-astra
& $py cli.py import-replay
& $py cli.py import-replay --file .\02_replays\samples\real-match.xml --output .work\my-replay
~~~

`play` 是终端人机，玩家可选 DH、M、K 三套冻结牌表，代表寻罪克瞎、直伤法和血 DK。输入候选编号，换牌时选列出的“换掉”组合，选择“全留”会保留起手。`?` 显示卡文，`q` 退出。对方由 `--opponent` 选择。存档沿用原 Agent 记录格式，玩家侧历史字段叫 Astra、对手侧叫 V6，真人提交的 reply.source 是 human。

`agent` 默认展示已有记录的一个决策。`audit-astra` 从头复走六局，核对历史选项和账单，两个命令都不需要密钥。付费实验另见 [Astra](../06_llm_agents/README.md)。导入示例应有 6,059 个事件、47 个决策、24 个进入训练的样本。查看 `.work/replay-demo/decisions/` 中的报告、样本、拒绝原因和检查点。

## 4. 先训练一个最小模型

~~~powershell
& $py cli.py train smoke
& $py cli.py train bc --deck dh --epochs 1
& $py cli.py train bc --deck druid --epochs 1
& $py cli.py train rank
& $py cli.py train mage-heads
~~~

- `smoke` 在小样本上训练一轮，检查训练器能否写出 best.pt。不要把这一步的数字当正式实验结果。
- `bc` 从当前随包数据重新训练一版，默认 CPU 一轮。七套牌均有入口，具体数据版本见[数据说明](../03_models/datasets/README.md)。用原训练器的参数控制模型宽度、种子和批量。数据包年代和当前策略版本可能不同，例如硬币贼随包训练用 R2，推荐比赛权重为 R1。旧训练器会输出历史测试指标，禁止据此选择新配置。
- `rank` 从 3,105 组来源对局的记录取数，按原先选择的正则项重算两个评分模型，核对训练摘要和冻结系数。无需重跑对战。
- `mage-heads` 读取 m00 和 452 局的近邻数值包，重新拟合 32 个独立评分头。该命令输出可合并的局部参数，未替换任何发布权重。训练和重合度在[法师页](../05_decks/burn_mage/README.md)解释。
- 训练命令都写入 `.work`。原快照不安排新 PPO。PPO 源码与已知复现边界见[模型索引](../03_models/registry/README.md)。

## 5. 复跑比赛

~~~powershell
& $py cli.py swiss --rounds 1 --workers 2
& $py cli.py swiss --rounds 10 --workers 2
~~~

第一句本身就会打 140 局，快速验证优先用 replay 或 duel。第二句复用已完成轮次，补到第十轮，两句均不会覆盖历史结果。输出在 `.work/swiss/`，中断后用相同代码和相同参数再执行。更改算法、权重或规则后，先为已有 .work/swiss 结果另存一份，并设置新的运行标识，不能沿用旧结果比较。

## 出错时

1. `dotnet --list-runtimes` 必须有 Microsoft.NETCore.App 10.x。自定义安装可设置 `DOTNET_EXE` 为 dotnet.exe 的完整路径。出现缺组件或系统不允许载入 DLL 时，按[引擎重建说明](../01_engine/README.md)在本地重编译，保持系统安全策略。指纹有变时需另建实验和清单。
2. `doctor` 报哈希不匹配，先用 `git status --short` 检查文件是否损坏，`git rev-parse HEAD` 确认检出版本。不要直接取消校验。
3. Windows 中文乱码时可在运行前设置 `$env:PYTHONUTF8 = '1'`。Python 依赖请装在同一个 3.13 环境中。若用 uv，命令为 `uv pip sync --python .venv/Scripts/python.exe --index-strategy unsafe-best-match requirements-lock-win-py313.txt`。安装源应只用 PyPI 和 PyTorch 官方 CPU 源。
4. 若改动搜索策略后对局分歧，记录第一个发生分歧的半回合、可见摘要、候选编号与目标，另附两边种子和座位。分享前移除密钥、API 请求头和玩家身份。
