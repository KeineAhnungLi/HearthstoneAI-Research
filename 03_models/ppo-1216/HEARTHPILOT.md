# HearthPilot 可以接到哪里

核对日期为 2026 年 12 月 16 日。参考对方[固定提交](https://github.com/AmazingAmbudance/HearthPilot/tree/0e769f34b01df99971c8bd3b443809fa6dfacecf)与[发布权重](https://github.com/AmazingAmbudance/HearthPilot/releases/tag/V6)。目前只做过接口审阅，未运行第三方模型或跨项目比赛。对方的自述战绩没有纳入我们的榜单。

## 可行路径

HearthPilot 的 FasterStone 和本项目都来自 SoloStone。两边都使用 .NET 10，也都以 37.2.2 为背景。分叉后桥接协议、模型结构、卡牌数据和补丁各自变化。不能直接替换 DLL 或让 PolicyRunner 读取对方的检查点。优先保留一个引擎决定胜负，另一方只返回建议。

- 用这里的 hotfix 规则开一局。将当前操作方可见的英雄、手牌、场面、手牌费用、公开附魔和公开历史转成对方的 [AdvisorRequest](https://github.com/AmazingAmbudance/HearthPilot/blob/0e769f34b01df99971c8bd3b443809fa6dfacecf/exp/AutoStoneAdvisor.cs)。牌组列表按可合法得知的信息提供。不要传真实牌序、对手手牌、随机数、其他候选的模拟结果或当前实选。
- 参考[逐行 JSON 客户端](https://github.com/AmazingAmbudance/HearthPilot/blob/0e769f34b01df99971c8bd3b443809fa6dfacecf/client/decision_client.py)和[动作转换](https://github.com/AmazingAmbudance/HearthPilot/blob/0e769f34b01df99971c8bd3b443809fa6dfacecf/exp/AdvisorEngine.cs)。逐局隔离会话。换牌用起手实体的集合匹配，打出、攻击、技能按来源实体、目标实体、位置和分支匹配。两边动作编号可能完全不同。重复卡名不能单凭名称匹配。
- 发现、抉择、再次选目标都用当前引擎实际给出的候选重新请求。发生随机结算或抽牌后重新生成可见快照。对方返回多步计划也只先执行一步。没有唯一合法映射时保留未匹配原因，不得默认选第一个动作或结束回合。
- 先验证奥术封印费用、克苏恩多段选目标、同名动作与换牌。我们的热修对战入口使用 5 费封印。仅凭对方的 [效果代码](https://github.com/AmazingAmbudance/HearthPilot/blob/0e769f34b01df99971c8bd3b443809fa6dfacecf/fasterstone/engine/SabberStoneCore/src/CardSets/Client/Sets/BE/ArcaneSeal.cs)不能确认运行时的面板费用。必须实测两边相同局面的合法动作。
- 第一阶段建议选双方都有的同一副 30 张牌，冻结双方权重和每步时限，使用独立种子换座。先看状态重建与合法动作命中率，再统计完整比赛、不完整比赛、超时、重建失败及搜索耗时。两组条件分别比较裸策略和各自的完整搜索。若某一方不提供裸策略接口，不得按裸模型胜率汇报。

## 建议先借鉴的部分

1. [搜索策略](https://github.com/AmazingAmbudance/HearthPilot/blob/0e769f34b01df99971c8bd3b443809fa6dfacecf/exp/AutoStoneSearch.cs)把有限预算逐轮集中到更有希望的动作。我们现在的随从萨主要靠最多 29 次预览和人工评分。可以先按相同调用数、相同墙钟两套口径比较。
2. [专家迭代训练器](https://github.com/AmazingAmbudance/HearthPilot/blob/0e769f34b01df99971c8bd3b443809fa6dfacecf/exp/train_autostone.py)能利用搜索改进的分布和模拟结果。我们已做过一次打脸术的单动作蒸馏。下一次可保存根动作访问分布、估值和覆盖情况，保留不确定性，避免把一个低把握动作变成唯一答案。
3. [推理服务](https://github.com/AmazingAmbudance/HearthPilot/blob/0e769f34b01df99971c8bd3b443809fa6dfacecf/exp/autostone_gpu_server.py)把多个模拟进程的请求合批。我们当前是各 CPU 进程独立逐手推理，GPU 只负责优化步骤。先测每步耗时构成，确认推理占比再决定是否迁移。

