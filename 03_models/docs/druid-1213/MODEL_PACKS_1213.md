# 12 月 13 日克德策略对照

本机目录为 local\druid-1213\model。以下是研究复现说明，最终测试成绩见单独生成的 paired.json。所有命令应在本目录执行。

## 比较口径

三个模型使用同一份 DeckPolicy 代码。每个可见对象对应一个 token，已知牌表、公共行动历史、当前英雄与随从、手牌、面板数值均来自决策时刻。标准 Transformer 使用 128 维、3 层、4 头。每个候选由全局向量、来源、目标、选中对象、动作种类和位置等特征评分，屏蔽非法候选后做交叉熵。动作后果只包含当下能直接推算的费用和基础攻击交换等信息。未知影响有独立掩码，无后续牌序、真实伤害结算、对手暗牌或胜负输入。

通用模型在旧版 11 职业训练数据上从头学习。克德专精只学习本次新取得的前千克德数据。混合通用把两份训练分组合并，保留统一牌号映射，每个来源的训练行都只加入一次。三者都在训练时额外采换牌行，让换牌约占 20% 训练抽样。专精和混合通用采用同一批克德验证局。通用模型只按历史内部验证局选轮次。固定训练六轮，按 20% 换牌负对数似然和 80% 其他决策负对数似然加权选择权重。应同时报告模型词表大小、训练量及验证来源差异。

旧验证集和测试集只查别名，不打开其训练标签。新克德的独立测试按整局 match_key 的带前缀 SHA-256 落在前 15% 哈希区间划定。余下对局重新按整局哈希排序，约 10% 作为内部验证。四种别名包括 replay_id、match_key、source_sha256、provider_id。每个分组的成员摘要保存在本机 membership.json。此次测试按整局隔离，记录者有重叠，不能解释为留出新玩家后的表现。

录像确认了本人排名、标准模式、原始牌表和录制时间。实际 XML build 为 258741 的录像保留源值，若属于 HSGuru 37.2.2 当前目录、真实时间落在本批审核窗口且有奥术封印，才可进入本轮热修对应样本。构筑需含 BE_013 和 BE_EVENT_106，和三套公开参考牌表之一的重复卡计数交集至少为 24/30。目录标注和版本证据无法证明每个动作的模拟器还原。

## 复现步骤

1. 用历史原训练区导出通用数据。默认拒绝覆盖已完成的包。需要复查现成数据时只运行 verify_pack.py。

~~~powershell
$env:TMP = $env:TEMP = (Resolve-Path ..\temp).Path
python -B export_bc.py --scope general
python -B verify_pack.py general-pack
~~~

2. 处理 strict/active/approved.json。第一批直接证据没有有效的选择攻击标签，用于检查数据覆盖。增强路径基于同一批真人动作，由 SoloStone 筛选缺目标合法性标记的候选。原始行保留，没有把模型猜测当成真人选项。新增行要注明候选是引擎恢复所得。

~~~powershell
python -B prepare_specialist.py
python -B prepare_specialist.py --export
python -B audit_recovered.py
python -B prepare_specialist.py --approved ../strict/enhanced/approved.json --reference split-local/split.json --run recovered/split-local --out recovered/specialist-pack --export
python -B build_joint.py
python -B verify_pack.py joint-pack
~~~

增强版和直接证据版的资格清单、录像成员、训练、验证、测试切分必须一致。严格脚本先保留测试，再检查开发数据至少 100 个有用整局和 80 个已核验换牌整局。换牌取自真实候选并核查换牌后的实体返回。单选需要候选可见、同一记录者、相邻的一次选择和唯一答案，包含多种发现、技能和组件效果，不能全部笼统计作发现。

3. 仅把 general-pack、recovered/specialist-pack、joint-pack 内部的脱敏数字张量、两份 JSON 和两个 Python 文件交给 Kaggle 私有任务。旧录像、玩家、源标识、split-local、测试局、评估脚本及输出均留在本机。每个任务在独立工作目录运行。

~~~bash
python -B "$PACK/train.py" --out /kaggle/working/bc --epochs 6 --batch 96 --device auto
~~~

4. 三个权重都核验完成后，在本机打开新独立切片。此命令需要 best.pt 旁边保留训练时的 metrics.json。只在最终评估时执行，避免反复调参。

~~~powershell
python -B paired_actions.py --general ../kaggle/general/result/bc/best.pt --specialist ../kaggle/specialist/result/bc/best.pt --mixed ../kaggle/joint/result/bc/best.pt --run recovered/split-local --mixed-pack joint-pack --out comparison-local
~~~

paired.json 给出相同候选下的真人选项命中率、负对数似然、换牌整手和逐卡表现、克苏恩四选一、伊莉斯组件、其他真实选择、攻击和其他动作，以及原始证据和引擎恢复样本的分组分数。差异采用以整局为单位的配对重采样，报告 5,000 次重采样的描述性 95% 区间。这里的 Top-1 是完全命中真人实际动作的比例，未给等价动作或更优打法加分。实战强弱另需在统一的 SoloStone 环境中验证。
