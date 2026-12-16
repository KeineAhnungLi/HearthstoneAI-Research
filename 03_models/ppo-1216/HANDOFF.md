# 换设备后给执行 Agent 的操作单

把下面第一段直接交给执行者。机器只要能读私有仓库即可。默认不花任何 API 费用，不自动申请或创建云任务。

> 使用 codex/research 上的 03_models/ppo-1216。先读本文件、TRAINING.md 和仓库 AGENTS.md。在仓库根目录运行 doctor 和固定种子 261216106 的 --verify。通过后，只用 2 个 CPU 进程，从已发布主厨德 PPO 在 hotfix 上续训 4 个有效终局，换座评估 1 对。报告提交号、环境、规则、成功和失败数、checkpoint 路径与 SHA、基线和新策略分母。未明确要求长训时到此停下。不要更换规则、换留出集、改 seed、删失败记录、覆盖权重、重复提交任务或替我申请 GPU。

## 1　装环境

- 使用 Git 和有该私库读取权限的账号。已经有工作副本时先看 git status，避免覆盖本地改动。旧的 v0.1-research 标签没有本批权重。
- 新机器安装 64 位 Python、.NET 10 Runtime。Windows x64 已验证 Python 3.13.7、Torch 2.15.0+cpu、.NET 10.0.5。历史训练在 Kaggle Linux。此便携版的 CUDA 更新路径需在目标机器再做 4 局验收。
- 运行目录建议 3 GB 以上空闲。持久卷保留仓库与 .work。不要把账号、口令、训练日志、未公开录像写进 Git。

~~~sh
git clone --depth 1 --branch codex/research https://github.com/KeineAhnungLi/HearthstoneAI-Research.git
cd HearthstoneAI-Research
git rev-parse HEAD
dotnet --list-runtimes
python --version
~~~

Windows CPU 新环境在仓库根目录执行以下命令。后续示例中的 python 指这个环境的解释器，可直接换成 .\.venv\Scripts\python.exe。

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-lock-win-py313.txt
.\.venv\Scripts\python.exe -I -B 03_models/ppo-1216/run.py doctor
~~~

Linux 或已有 PyTorch 镜像先检查以下命令。这个模块不需要完整的回放、爬虫或大型语言模型依赖。如 PyTorch 不可用，按[官方安装选择器](https://pytorch.org/get-started/locally/)选系统、Python 与驱动匹配的版本。已有 CUDA 镜像不要安装仓库根目录的 CPU 锁文件。缺少 .NET 时用微软的 [.NET 10 运行时](https://dotnet.microsoft.com/download/dotnet/10)，确保 dotnet 在 PATH 中。

~~~sh
python -c "import torch,numpy;print(torch.__version__,torch.version.cuda,torch.cuda.is_available(),torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'cpu')"
python -I -B 03_models/ppo-1216/run.py doctor
~~~

doctor 先核对文件校验值，检查六份策略、训练局数、价值头和优化器状态，载入原始对手，最后让 4 费和 5 费引擎各启动一次。成功末行含 OK 6 PPO。失败先停，不要通过删除断言、重写 sha256.json 或换一份同名权重来通过。

## 2　最小验收

~~~sh
python -I -B 03_models/ppo-1216/run.py duel cook minion --seed 261216106 --verify
python -I -B 03_models/ppo-1216/run.py train cook --start published --rules hotfix --games 4 --eval-pairs 1 --workers 2 --device cpu
~~~

第一条核对 74 和 90 手。第二条会做 4 个新训练终局，用 1 个独立评测种子让原策略和新策略各打两个座位，额外打 4 局。输出目录以终端打印的 Output 行为准，训练数据留在 .work/ppo-1216/train-cook-*。只认可 receipt.json 中 additional=4、prior=10016、eval_complete=true 和两臂各 2 局。完整策略文件为 druid_cook-ppo.pt，检查 progress.json 的 last.gradient_steps 大于 0。少量胜负不能判断强度。

如需验证对手适配，再运行下列一对，共 77 和 74 手。第二条演示关闭双方搜索。普通对战 --pairs 2 就是 4 局。--left-checkpoint 可以指定本仓库 .work/ppo-1216 下本机训练的策略文件，同时必须选择同牌组的左侧代号。

~~~sh
python -I -B 03_models/ppo-1216/run.py duel minion dh --seed 261216502 --verify
python -I -B 03_models/ppo-1216/run.py duel cook minion --seed 911612100 --pairs 2 --raw
~~~

## 3　看清三种运行目的

| 要做的事 | 传入参数 | 影响 |
|---|---|---|
| 从最新公开给协作者的策略继续 | --start published --rules hotfix | 载入第 10,016 局的网络、价值头和 AdamW，保留最初 KL 参考，使用新种子和 5 费封印 |
| 从 BC 在新补丁重训 | --start base --rules hotfix | 新价值头、新优化器、新种子，建立新补丁基线 |
| 按当时的实验重做 | --start base --rules training | 使用原 4 费引擎和原实验种子，比较复现情况。五条直接路线用 CPU，warm 完整蒸馏路径用 CUDA |

不要混用原实验评测、热修循环赛及本次续训对手。训练工具全部关闭。新环境未指定时使用第一行。技术参数见 [TRAINING.md](TRAINING.md)。

## 4　获准后再开长训

先在目标机器用第 2 节的同一条 4 局命令，把 --device 改为 cuda 试一次。看到 CUDA True 只表示能发现设备，不证明更新已成功。若未指定使用 GPU 可继续用 CPU。建议从 4 个采样进程开始，比较 4、8、12 进程在相同协议、种子、批量上的实测用时和失败数，再选进程数。不要同时提交这些作业。长训采用同一运行环境续跑。

~~~sh
python -I -B 03_models/ppo-1216/run.py train cook --start published --rules hotfix --device cuda --workers 4 --full --confirm-long --pause-after 1
~~~

这条在第一批 64 个有效终局及一次完整 PPO 更新后主动暂停。查看 progress.json 和 last.pt，确认路径在持久卷、损失有限、训练有梯度。恢复前确认原进程已退出，复制整个运行目录和同一提交。以下 RUN_DIRECTORY 替换成刚才打印的真实目录，去掉 --pause-after。命令必须保留原训练参数和环境。

~~~sh
python -I -B 03_models/ppo-1216/run.py train cook --start published --rules hotfix --device cuda --workers 4 --full --confirm-long --resume RUN_DIRECTORY
~~~

如已获准连续完成，不需要主动暂停，第一条省略 --pause-after 1 即可。--full 目标为 **新增** 10,016 个有效终局，published 结束时累计 20,032 局。另评估 100 对种子，起点与更新版各 200 场。--full 和 --games、--eval-pairs 不要同时填写。自定规模例子为 --games 256 --eval-pairs 10 --confirm-long。单次最多新增 10,016 局。--workers 控制采样进程数，--device 仅控制参数更新。

## 5　故障和交付

1. 每个完整采样批更新后原子替换 last.pt。进程被抢占时仅重做上次完整落盘后的工作。恢复使用同一输出目录和同样参数。若本批已写完但未评估，会直接评估。已有 receipt.json 表示本次运行已经关闭，先读报告，不能重复续跑同目录。
2. 断在第一批前且没有 last.pt 时，原命令带 --resume 从该运行的起点重新生成第一批。缺失模型、版本冲突或出现非有限损失应保留错误信息停下。在共享文件系统上确认支持进程文件锁，同一目录只允许一个写入进程。
3. 有 unresolved.json 时保留坏种子、对手、座位和错误，先定位引擎问题。训练失败槽位允许有限重试，评测没有按输赢补局。评测不全会写明 eval_complete=false 后非零退出，不得报成完整 200 局。
4. 交付时带上 git rev-parse HEAD、run.json、receipt.json、progress.json、*-evaluation.json、最终 *-ppo.pt 和 last.pt。用 checkpoint 哈希区分不同机器的产物。不要上传含本机路径的私有故障日志。普通任务无需改 GitHub 权限，也不需要向 Kaggle 发送数据。

## 已做的换机检查

在 Windows 独立导出 Git 索引的干净目录，只拿本模块运行 doctor，双版本开局成功。主厨德从 10,016 启动，4 局新增 174 条训练决策，写盘暂停，另起进程从 last.pt 完成换座评估，终局和两臂均完整。随从萨另测 4 局和 182 条决策。术士蒸馏另测 4 局，使用 CPU 小样本模式。在本机另复走两对共 315 手，动作、观察摘要、权重和结果一致。以上不包含 H20 或 P800 实机验证。

