# 逐手决策实验

## 不花钱的看法

打开[可逐手回看的页面](../07_evaluation/swiss/Astra与法师复盘.html)。在仓库根目录执行 `python cli.py agent --deck M --seat 0` 查看一份真实提示输入与选择。执行 `python cli.py audit-astra` 逐手核验正式 API 六局，核验另一组人工编排的 Codex 会话记录可用 `python 06_llm_agents/arena/validate.py`。

同一套引擎和对手，三份起始牌表各一个种子，两次交换座位。对手为寻罪克瞎 V6 固定重训版。样本量仅够复盘具体判断。

| 使用的牌表 | 种子 | 正式 API 两局 | 同局本地对照 |
|---|---:|---:|---:|
| 寻罪克瞎 | 7271413 | 2 胜 | 1 胜 |
| 直伤法 m24 | 7271414 | 0 胜 | 0 胜 |
| 血 DK | 7271415 | 1 胜 | 0 胜 |

另一条 Codex 会话路径合计 4 胜 2 负，提示内容的卡牌标识方法有差异，单独保存。正式 API 结果为 3 胜 3 负。计费日志只涉及正式 API 的 198 次调用，输入 262,919 token，输出 9,678 token，缓存命中 0，合计 **2.901692 美元**。当次计价按每百万输入 8 美元、缓存读取 0.4 美元、输出 40 美元记录。旧费率用于对账，重新调用前另行核实。

## 一步怎样进到引擎里

1. [battle.py](arena/battle.py) 通过 `EngineSession.observe` 取到行动者可见状态，`arena.project` 附带自己的起始牌表，拒绝对方隐藏的手牌、牌库、秘密和发现候选。种子、对手套牌和内部模拟状态留在宿主进程。不可把整个对局文件直接喂给决策模型。
2. `projection` 按持有者和区域生成中文局面，提供回合、费用、身材、武器、资源、手牌、卡文、最近 14 条公开动作以及合法候选。每一个编号已绑定动作、目标、站位和分支。换牌列出的是要换掉的牌。发现时提供本次实际出现的合法选项。卡牌实体编号只在这一步有效。
3. [系统指令原文](prompts/system.en.txt)和[中文策略原文](prompts/guide.zh.txt)从实际代码常量提取。正式 API 每次单独决策，模型 `gpt-6.3-astra`、推理强度 low、最多输出 1,536 token、无本地模型建议、无工具。通过 [提供方适配器](providers/local_coach_agent.py) 构建请求，动作返回格式如下。
   
   ~~~json
   {"action_id":"0","reason":"这一步可以保留后续费用。"}
   ~~~

4. [api_match.py](arena/api_match.py) 校验当前输入摘要、回执和返回编号。`Game.advance` 复核合法掩码，向本地进程提交含当前 revision 和动作 index 的 act。只有唯一合法动作时自动执行，不发请求。新局面出来后重新生成候选，随机结果不预知。
5. [check_api.py](arena/check_api.py) 不依赖账号，重新创建对局，复核每步可见摘要、选项、实选、终局、198 张回执和[去掉连接信息的账单](arena/api/costs.json)。[汇总](arena/api/usage.json)和[逐局明细](arena/api/verification.json)可单独阅读。`arena/side0`、`arena/side1` 是另一条实验路径，`arena/control` 为纯本地对照。

## 自行启动一次付费实验

默认完全离线。仅在个人已获授权并检查费率后，从进程环境提供 `OPENAI_API_KEY`。仓库不加载桌面文件。请勿将 key 填入源码、命令历史或任何会提交的文件。以下命令是会产生费用的示例。

~~~powershell
python cli.py agent --live --budget 1.00 --model gpt-6.3-astra --deck DH --seat 0
~~~

三套牌和两个座位共享 `.work/live-astra/shared.sqlite3`。首次启动确定总预算，后续沿用相同金额；本地守卫按历史费率估算与预留，不能替代服务商的账户限额。账本、决策编号和逐步回执共同防止重复扣费。若状态为未确认、返回非法或预算不足，会暂停当前对局。先核对已有回执与账单，避免删除账本重试。不要在两个进程同时跑同一牌表同一座位。发布验证不会调用付费服务。
