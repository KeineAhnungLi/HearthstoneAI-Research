# HearthstoneAI Research

**12 月 16 日更新**　[五套牌、六组 PPO 和续训状态](03_models/ppo-1216/README.md) · [换设备给 Agent 的操作单](03_models/ppo-1216/HANDOFF.md) · [热修后 1,080 局](03_models/ppo-1216/report/总表.csv)。新内容在默认分支 codex/research。下面的冻结标签保持旧版。

**v0.1-research · 2026-12-14 · 私有研究快照**

一个可以在普通电脑上对战和复盘的标准模式 AI 实验环境。我们用真人回放训练模型，在模拟器里让模型继续对战，再用搜索比较同一局面的多种打法。当前最值得复现的结果是寻罪克瞎。固定同一套神经网络，在 180 个已打过的对局里加入九种搜索策略，合计从 109 胜升到 127 胜。样本有重复对手和种子，详情见[受控对照](09_research/README.md)。

**第一次看项目**　[给协作者的两页说明](研究速览.md) · [七个卡组](05_decks/README.md) · [操作手册](08_usage/README.md) · [评估方法](07_evaluation/README.md) · [验收记录](08_usage/验收记录.md) · [版本表](03_models/registry/versions.csv)

**直接看一局**　[棋盘播放器和精选对局](07_evaluation/swiss/board/README.md) · [单独下载播放器](https://github.com/KeineAhnungLi/HearthstoneAI-Research/raw/refs/heads/codex/research/07_evaluation/swiss/board/replay.html)

下载后双击打开，默认停在 V3 剩 3 血、对方 28 血的第 38 步。点顶部对阵，可选二费抉择、13 点斩杀，或看前四名交手的全部 8 局。播放器在默认分支，下面的冻结标签保留原貌。

**先看录像**　把仓库下载到本机，在浏览器打开 [1,400 局瑞士轮战报](07_evaluation/swiss/瑞士轮战报.html) 或 [Astra 逐手理由和 16 局漏斩](07_evaluation/swiss/Astra与法师复盘.html)。这两份页面有内嵌数据，GitHub 代码预览不执行页面脚本。

## 五分钟入门

使用 64 位 Windows、Python 3.13、.NET 10 运行时及 Git。CPU 即可。仓库自带权重、冻结引擎和卡表，基础对战不需要游戏客户端、GPU、第三方账号或模型 API。安装依赖需要访问 PyPI 和 PyTorch CPU 下载源。用已获该私有仓库读取权限的账号克隆。

~~~powershell
git clone --branch v0.1-research --depth 1 https://github.com/KeineAhnungLi/HearthstoneAI-Research.git
Set-Location HearthstoneAI-Research
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-lock-win-py313.txt
.\.venv\Scripts\python.exe cli.py doctor
.\.venv\Scripts\python.exe cli.py duel --a dh --b blood-dk --games 2
~~~

也可以在仓库目录执行 `.\bootstrap.ps1`。新实验输出写入 `.work/`。要改代码，先从标签创建自己的分支。所有入门命令默认离线，明确传入 `agent --live` 才会调用付费接口。

## 从哪里读起

| 入口 | 能解决的问题 |
|---|---|
| [01 引擎](01_engine/README.md) · [逐项补丁](01_engine/变更.md) | 从源码构建模拟器，查规则版本，区分上游与本地改动 |
| [02 回放](02_replays/README.md) · [可选数据包](02_replays/发行数据.md) | 导入一局，定位被拒绝的样本，从私有发行页获取 5,060 个匿名视角 |
| [03 模型](03_models/README.md) · [训练数据](03_models/datasets/README.md) · [名册](03_models/registry/README.md) | 训练行为克隆，查历史 PPO、预训练、评分器与参数 |
| [04 搜索](04_search/README.md) | 改规则、比较整回合终点、从数据重算路线分数 |
| [05 卡组](05_decks/README.md) | 当前版、基线、历史策略、训练集和卡组码 |
| [06 Astra](06_llm_agents/README.md) | 阅读真实提示词、检查模型看到的信息，离线复核决策与计费 |
| [07 评估](07_evaluation/README.md) | 复走保存的对局、查看失误、换座对比 |
| [08 使用方法](08_usage/README.md) | 人机对战、跑实验、训练、故障排查 |
| [09 研究记录](09_research/README.md) | 已得到哪些结果，哪些推断仍需验证 |
| [权重索引](artifacts/manifests/checkpoints.json) | 116 个文件、逐份 SHA-256、训练配置和引用关系 |

## 复现边界

- 这版冻结 37.2.2 候选规则，包含研究使用的无界面 SoloStone 源码和运行件。旧实验的训练补丁、数据和推理方式各不相同。请看卡组页中的具体年份、实验和样本口径。
- 历史赛程、动作、权重、模型代码、汇总、训练数据和可用样例按实际留存情况打包。完整游戏客户端、外部服务凭据、含真人标识的原包、未保存的 PPO 轨迹和某些早期中间检查点不在交付范围。见[版本说明](CHANGELOG.md)。
- 第三方代码的许可和额外声明随源码保留，见 [SoloStone 声明](01_engine/solostone/NOTICE) 与 [许可](01_engine/solostone/LICENSE)。仅限已授权的协作者使用研究快照。
