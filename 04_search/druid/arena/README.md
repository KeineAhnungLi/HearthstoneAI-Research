# 克德四组对战验收

只对比已冻结权重的动作选择。通用、专精与旧模型都使用同一份 30 张克德牌表 6c44775c6ff0。它含两张奥术封印。换牌、普通动作、发现等都由当前行动方从可见合法动作里取最高分。禁用额外搜索、TurnGuard 和启发式改选。对手之一使用以前已训练完的固定瞎子权重，全程不更新参数。

## 审查口径

- 旧通用、原始新通用、加入同一批克德训练局的新通用、前千克德专精分别对三个固定对手。主比较为 joint 减 specialist 的每局得分差。原始新通用留作跨版本、未见新卡的参照。
- 对寻罪克瞎使用 17200000–17200049，对随从萨使用 17210000–17210049，对旧通用执掌的克德使用 17220000–17220049。各种子每个模型都换座，两座的主动权互换。同一个对手、种子和座位下，不同权重的双方初始手牌摘要必须相同。后续动作不同可能改变随机数消耗。
- 瞎子是已冻结的 PPO B。随从萨和旧克德用的是同一份旧通用模型。随从萨牌表 817799ef3eaf。该基线测试不能推算真实天梯胜率。
- 四个版本合计 1,200 局。只有指定对手和种子的全部版本、两座都完赛的对照组才进入主表。胜记 1 分，平记 0.5 分。对比以同种子换座作一对，按对手分层重复抽样 20,000 次给出 95% 百分位区间。引擎异常单列，不计为平局。
- 17300000–17300049 独立做 100 局内战，由 joint 与 specialist 直接对打。没有 joint 权重时退回 general 与 specialist。两组互为对手，仅计实际发生的 100 局，单列在 head_to_head_only。主表不含这批对局。
- 数据包只带推理权重、对战代码、引擎运行文件、固定牌表、哈希和官方 .NET 10.0.13 Linux 运行时。没有任何真人回放、回放 ID、仓库目录或密钥。核心引擎 DLL 与冻结版逐字节一致，Bridge 与 HsSim 仅改 RSDS 段本机调试符号路径，偏移、长度和前后摘要见 protocol.json。
- 21 项定点通过只说明已有验收项通过。该项目使用的仍是 SoloStone 修改版，不能推断与正式服全部机制一致。

## 准备和运行

在 D 盘本目录执行，输入为三份 Kaggle 私有训练结果。只提交本次生成的 dataset 和 kernel 两个目录。

~~~powershell
$env:TEMP=$env:TMP=(Resolve-Path ../temp).Path
$env:PYTHONDONTWRITEBYTECODE='1'
python -B assemble.py --name paired --general ../kaggle/general/result/bc/best.pt --joint ../kaggle/joint/result/bc/best.pt --specialist ../kaggle/specialist/result/bc/best.pt --bundle
python -B -m kaggle datasets create -p paired/dataset
python -B -m kaggle kernels push -p paired/kernel -t 10800
python -B -m kaggle kernels status keineahnung810975/paired-druid-1213-paired
python -B -m kaggle kernels output keineahnung810975/paired-druid-1213-paired -p paired/output
python -B check_results.py --outputs paired/output --source paired
python -B paired_review.py paired/output
~~~

提交数据时保持私有默认值。只使用本账号的私有 CPU 任务，禁网。脚本的 Linux 运行时由微软官方发行元数据中的 SHA-512 锁定。运行时文件已在本目录下载并核对，任务内只解压并运行。打包器不调用网络。

## 结果与原始记录

- frozen.json 记载配对种子、顺序、工具开关和输入校验清单摘要。receipt.json 给出实际任务用时、输入包摘要和进程数。
- results.json 中 all 仅统计固定对手，head_to_head_only 专列两模型直接内战。
- check_results.py 核对权重和输入包摘要、种子序列、动作索引、结果数与故障，再根据逐局记录重算，输出 reconciled.json。
- paired_review.py 使用核对后的记录写 paired-review.json 和 flip-index.json。翻转是相同对手、种子、座次下结果从输变赢或从赢变输，记录首次动作分歧。仅从分歧无法认定该步导致了最终胜负。
- paired-traces.zip 每局一份 JSON。trace 每步依次记录引擎回合、行动座次、零基动作序号、合法动作数、动作摘要、动作类型、来源卡 ID、目标卡 ID、选择卡 ID 列表。换牌中的列表表示换掉的卡。对局文件名按种子、对手、座次、版本组成。
- check1、checkmixed、checkredacted 只做运行验收，不纳入正式结果。运行 python -B check_results.py --smoke 可以重核 6 局旧基线共 434 手在不同进程数与脱敏前后的完整选择轨迹。dry、redacted 中的通用权重来自小样本试跑，禁止当作正式模型。

## 离线中文复盘

在 check_results.py 与 paired_review.py 执行完毕、../model/comparison-local/paired.json 准备好后运行 `python -B compare_page.py`。双击本目录生成的《克德对照复盘.html》即可查看。自定义输入可以通过 `--out <Kaggle输出目录> --offline <离线paired.json>` 指定。单文件嵌入去重的文字记录和中文卡名，不依赖服务进程、图片或外部资源。

页面默认选中通用＋克德对专精的胜负翻转组，可切换模型、对手、座位或先后手。并排只对齐动作序号，首次分歧之后的两列即使步数相同也可能已是不同局面。直接内战页面每行一对同种子换座，胜负均从专精视角读取。生成器会核对正式权重与离线模型的文件摘要。运行 `python -B compare_page.py --check` 只读 6 局旧基线测试文字编码，不会生成示例页。
