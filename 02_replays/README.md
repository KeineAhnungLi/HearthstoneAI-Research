# 回放采集、导入与对齐

[下载独立的 5,060 份标准化观察记录](发行数据.md) · [观察视角索引](manifests/observed-corpus.json) · [训练数据](../03_models/datasets/README.md)

从交接包根目录执行。示例适用于 Python 3.10 以上，在 Python 3.13 实测。

~~~powershell
python -B 02_replays/import_replay.py --demo --output .work/replay-demo
~~~

示例来自一场实际 HSReplay 对局。只保留解析器使用的结构化字段，删除账号、昵称、原录像标识、绝对时间、随机种子、未知节点及自由文本。实测导入 6,059 个事件，提取 47 个决策，其中 24 条通过当前导出筛选。示例仅用于验证导入与标签流程。样本和测试预计量不进入正式训练和留出清单。

导入输出包括 `replays/*.ssr.json`（观察事件），`replay-batch/*/summary.json`（来源摘要）和 `decisions/*`（决策、标签和拒绝原因）。卡牌定义从 `01_engine/data/catalog.sqlite` 只读载入。修改过的卡牌查表或独立样本可由 `--catalog` 指定。

~~~powershell
python -B 02_replays/import_replay.py --source match.xml --provider hsreplay --id replay-01 --output .work/my-replay
python -B 02_replays/import_replay.py --source match.xml --provider firestone --id replay-02 --metadata review-metadata.json --output .work/my-replay
python -B 02_replays/import_replay.py --source decoded-source.hsar --provider hsbox --id 00000000000000000000000000000001 --output .work/my-replay
~~~

HSBox 输入需要本地已解码的 HSAR 和 `hearthstone` Python 包。HSReplay / Firestone 也支持原下载模块能够解压的 XML 容器。Firestone 自带元数据时可提供记录方牌组。用户自行导入的原件输出会保留为审计所需的原始字段，分享前单独脱敏。

## 数据处理流程

1. `code/public_replay_collector.py` 接收经公开页面取得的列表。 `public_replay_download.py` 按清单取得明确共享的录像，`public_replay_import.py` 把观测事件序列化为 SSR。 `hsbox_batch.py` 与 `hsbox_wire.py` 负责已解码 HSAR。仓库提供的离线入口直接读取本地文件。
2. `replay_training.py` 按真实发生的事件重建行动者视角，从原生候选列表、送出动作或已对齐结算中提取标签。 `mulligan_cleaning.py` 验证换牌归还，`ranked_replay_clean.py` 和 `replay_patch_labels.py` 执行进一步筛选。缺失合法目标、实选不明确、候选只有一个以及补丁不明都应按各流程规则保留并统计拒绝理由。
3. `replay_rule_history.py`、`replay_engine.py`、`replay_candidate_repair.py`、`recompile_3702.py` 和对应审计对照引擎状态、合法动作及已观测后续事件。观测 SSR、可复现结算和可继续对战是不同能力。原客户端 RNG、暗牌、洗牌后顺序和全部历史附件可能无法恢复；人工构造的随机分支与引擎搜索结果不自动转换为人类标签。
4. 划分先按来源摘要去重，并按同一实际对局聚合不同视角。特殊实验另外实施记录者分层或整块划分。保留冻结留出和补丁边界；引擎修复后旧候选、战术过滤和模拟轨迹需用对应版本重算，关键动作覆盖与失败分类也应单列。交接后的版本选择需要使用原实验所标注的构建。

[历史源代码清单](manifests/source-index.json)记录了复制、路径移植和原始摘要。历史脚本默认依赖原实验的 `local/` 输入、模型和引擎版本，阅读时对照同目录的历史文档。正式离线入口可独立使用。

## 原始数据范围

历史 SSR 归档包含 5,060 个观测视角，合计 12,182,817,064 字节。 [脱敏清单](manifests/observed-corpus.json)保留记录数、字节数与发行版内对局视角别名。用一次性密钥建立不可反查的关联别名，清单内没有公开回放链接、玩家名或账号。原录像和原始客户端缓存由数据持有人保管。可训练的发布数据见模型目录。
