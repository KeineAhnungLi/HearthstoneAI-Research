# 模型训练与评估

从交接包根目录运行 CPU 小样本训练。依赖 `torch` 和 `numpy`。使用同一版 1213 BC 训练器和真实决策的匿名数值张量。实测成功完成一轮训练并写入 `best.pt`，样本含 153 条训练决策和 19 条内部验证决策。

~~~powershell
python -B 03_models/smoke_train.py --output .work/model-smoke
~~~

训练样本、原始训练器和元数据见 [小样本](samples/general-1213)。训练器校验 NPZ、特征代码和词表摘要，并丢弃填充后的非法动作分数。一次小样本运行用于检查张量、训练、验证和保存链路。小样本得分没有比较模型能力的统计效力。依赖可用时，训练与导入均无需网络。

## 方法和代码入口

| 训练或评估 | 对应入口 | 数据与解释 |
|---|---|---|
| BC / 动作级 SFT | `code/deck_policy.py`、`code/train_deck_policy.py`、`code/train_ranked_policies.py` | 对行动者可见状态与合法候选做编码，用实选候选的交叉熵训练。留存游戏、样本去重规则、受限标签和动作表示版本。该 SFT 是候选动作分类。 |
| 1213 BC Transformer | `code/experiments/{burn-1213,druid-1213}/model` | 原实验的动作后果张量包括可见费用、基础伤害、反伤和基础伤害是否致死。最多八类后果使用缺失掩码，不确定效果不可当成准确引擎预览。 |
| 3702 重建和模仿训练 | `code/run_3702_retrain.py`、`manifests/3702` | 先用对齐报告、战术审计与冻结划分建立训练集；可指定对应引擎、冻结清单及运行阶段。训练样本与原始录像分开管理。 |
| 近端策略优化（PPO） | `code/dh_scale_ppo.py`、`code/run_policy_only_ppo.py`、`code/burn_mage_transfer_ppo.py` | 需要初始模型、对手快照和兼容的运行引擎。记录种子、步数上限、GAE、clip、熵、参考策略 KL、对手与奖励口径；策略头实验与带 value head 的实验分别记录。 |
| 牌组策略和回合路线 | `code/train_general_policy.py`、`code/train_match_value.py`、`code/train_route_ranking.py` | 动作级 Top-k、标签 NLL 或路线标注衡量不同目标；路线与胜率须用完整赛局单独验证。 |
| 固定对手 / 瑞士轮 | `code/evaluate_general_policy.py`、`code/rogue_r2_frozen_eval.py`、`code/experiments/swiss-1214` | 用固定对阵、种子和座位交替复测。失败、超时、无法恢复和漏斩需分别记账。瑞士轮交互影响对手分布，只在相同赛制和阵容中比较。 |

运行历史核心工具可把两块共享源加入 Python 路径。例：

~~~powershell
$env:PYTHONPATH = "03_models/code$([IO.Path]::PathSeparator)02_replays/code"
python -B 03_models/code/train_deck_policy.py --help
python -B 03_models/code/dh_scale_ppo.py --help
~~~

训练需使用实际训练索引，按冻结对局组划分。文本清单保留研究划分、版本、数据量和发行版内别名；原路径、账号或平台录像标识已移除。带原实验上下文的脚本依赖对应的引擎修订、输入索引、对手、对局配置和工作路径。评估同一模型时还要固定合法候选来源与可见信息投影。

重要的评估区别包括动作级准确率、游戏级宏平均、关键动作覆盖、固定局面胜负以及整局胜率；原录像规则、补丁和记录者集中度影响适用范围。留出集用于最后测量，内部验证用于选择权重。Druid 初始划分 222 局，开发 193、留出 29，记录者交叉因此保留了身份别名供归组审计。3702 保存两个冻结划分和训练决策计数，血 DK 为 4,000 / 721 / 550，DH 为 1,201 / 131 / 167。

[历史代码清单](manifests/source-index.json)记录原件及交接版本摘要。完整数据和运行入口见本目录的数据说明。

**12 月 16 日更新**　[六份万局 PPO、训练配置与续训](ppo-1216/README.md) · [换机步骤](ppo-1216/HANDOFF.md)。下面仍是 v0.1-research 的旧版入口。
