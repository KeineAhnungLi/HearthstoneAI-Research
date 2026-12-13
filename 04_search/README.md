# 神经网络提议，搜索比较路线

## 寻罪克瞎

[启动适配器](../07_evaluation/swiss/dh_search_adapter.py)先读取同一份 PPO B 20,032 局权重的首选。换牌直接使用模型。其余阶段把行动者可见状态交给 [V4 决策流程](dh-pilot-1212/v4_policy.py)。候选生成和合法性依赖当前回合预览。预览不暴露对手手牌或牌序，在无法确定的随机边界停下，下一步重新看真实候选。不能仅凭过去算过的动作下标继续提交。

- [手工评分](dh-pilot-1212/hybrid_policy.py)和[早期局面](dh-pilot-1212/early_value_v2.py)决定哪些路线值得继续试。[斩杀证明](dh-pilot-1212/hybrid_proof.py)和[后期资源](dh-pilot-1212/closing_value.py)处理收尾阶段。阈值、搜索预算、人工分、特征种类和终点约束由研究者设定。
- [路线对照](dh-pilot-1212/v6_sample.py)在三个评分器有分歧时建立配对。两条路线从同一公开起点出发，每条各跑四组牌序与后续随机数，组内完全相同。3,105 个来源局面序列共提供 4,208 个不同起点、33,664 次续打。冻结训练集 3,813 个，其中 1,000 个胜率不同，留出 395 个。来源种子整组划分。
- [训练公式](dh-pilot-1212/v5_fit.py)定义 Δ 为第二路线减第一路线，y 为实测得分差减去 `0.025 × 人工分差`。固定版有 15 个特征差，动态版额外有 23 个随局面变化的交互项。岭回归求 `β = (XᵀWX + λI)⁻¹ XᵀWy`，续打打平的起点权重 0.25，其他为 1。[五折选择](dh-pilot-1212/v6_fit.py)按来源局分组，λ 均选 192。推理时将残差除以 0.025，节奏期最多增减 6 分，收尾期最多增减 12 分。
- `python cli.py train rank` 使用[原始索引](dh-pilot-1212/diagnostics/rank_v6/active_index.json)和同目录 sources.zip，逐来源核对哈希、牌序、动作、终局及分区，再按锁定的 λ 拟合并比较全部系数。保留结果在 .work/refit，正式权重不变。查看[当时的研究报告](dh-pilot-1212/diagnostics/rank_v6/实验报告.md)和[240 对复盘](dh-pilot-1212/diagnostics/rank_v6/配对复盘.html)。

## 克苏恩德与直伤法

- 克德的[适配器](../07_evaluation/swiss/druid_adapter.py)根据配置加载同一套[严格预演](druid/improved.py)与[规划器](druid/strategy.py)。留币、跳费、解场、威胁和终局路线均有手工约束。神经提议来自专精 BC。另见[牌组分析](../05_decks/druid_cthun/README.md)。
- 直伤法的[即时伤害](burn_mage/tactics/instant.py)、[跨回合](burn_mage/tactics/horizon.py)、[战术门槛](burn_mage/tactics/precise.py)与[法术顺序](burn_mage/math/burn_planner.py)用于历史实验。当前 m24 只使用构筑评分头。`m01-mage1`、`m01-mage2`、`m01-mage3` 是带三套战术的对照版。[构筑微调](burn_mage/variants/fit_heads.py)可通过 `python cli.py train mage-heads` 运行。旧页面与原脚本的其他相对路径用于溯源，优先使用根目录命令。
- 老版通用斩杀与 TurnGuard 见 [03_models/code](../03_models/code/)。不同年代的对战未必开启这些工具。读取每个版本的 adapter 和实际对战日志，再解释某一次改选。
