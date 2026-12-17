# 1× H20 + ceph 无人值守运行手册（12/17 11:00–15:00 UTC+8）

> **运行实录与复盘**：2026-12-17 4 小时 H20 实跑结果、`/jizhicfs/hearthstone-h20/` 归档清单与下阶段 T4 复盘教训见 [`09_research/h20-run-2026-12-17.md`](../../09_research/h20-run-2026-12-17.md)。

本目录包含 `FasterStone` 5 费奥术封印补丁、`ppo-1216` 6 卡组目标池 JSON 以及 4 个幂等脚本，全部中间文件与 checkpoint 直写 `${CEPH_ROOT}`（默认 `/ceph/hearthstone-h20`），避免容器 15:00 回收丢数据。

## 文件清单

| 文件 | 用途 |
|---|---|
| `fasterstone-arcane-seal-5mana.patch` | 将 HearthPilot `FasterStone` 中的奥术封印 `BE_EVENT_106` 从 4 费同步为 5 费（含 `Retail3722Proof` 与 `AdvisorLiveSmoke` 断言更新） |
| `hearthpilot-advisor-dormant-taunt.patch` | 修复 HearthPilot `AdvisorEngine.cs` 中苏醒休眠随从（如 `EDR_840t2`、`TIME_046`）被锁死在 `IsDormant=true` 导致绕嘲讽打脸的同步 Bug，并支持显式 `DormantTurns` 同步 |
| `ppo1216-6decks.json` | 对应 `03_models/ppo-1216/protocol.json` 的 6 套主力构筑（主厨德、随从萨、克苏恩德、法术萨、打脸术、寻罪克瞎）标准卡组代码 |
| `00_setup_ceph.sh` | 幂等初始化 `.NET 10`、`venv`、两仓库、5 费补丁编译验收、V6 权重下载与 `ppo-1216 doctor` |
| `01_run_cook_hotfix_ppo.sh` | `cook` 主厨德 5 费热修 `--device cuda` 续训（支持 `MODE=smoke\|bench\|full`） |
| `02_run_pilot_exit_5mana.sh` | 在 5 费补丁版 `FasterStone` 上从 V6 热启跑 ExIt 迭代标定（自动挂载/恢复 6 卡组池） |
| `03_sync_and_verify.sh` | 14:45 停机刷盘，检查锁与进程，生成所有 `.pt`/收据的 `SHA256SUMS.txt` |
| `04_repro_pilot_conclusions.sh` | 一键复现 HearthPilot 核心结论（0-search vs Gumbel vs 静态 EOT vs README Beam-EV 基线）及 H20 GPU 跨生态 H2H |
| `05_train_6decks_fasterstone.sh` | 将我方 6 卡组注入 FasterStone 启动 RL 训练，支持 `ALGO=exit`（ExIt）与 `ALGO=ppo`（原生 clipped GRPO/PPO），并可选接真实回放 `value-ft` 热启动 |
| `99_auto_reclaim.sh` | H20 侧到期前刷盘与归档守护（默认 `14:45 UTC+8` 或 `SIGTERM` 触发：优雅停进程、刷盘 `ceph`、`SHA256SUMS.txt`、可选 `BACKUP_REMOTE_DEST`/`BACKUP_GIT_PUSH=1` 外推、写 `READY_FOR_PULL.flag` 并保留 `${CEPH_ROOT}`） |
| `pull_from_h20.sh` | **Mac 本机自动拉回守护**（每 15 分钟 `rsync` 拉回 `.pt`/日志/摘要；监测到 `READY_FOR_PULL.flag` 立刻执行终拉并本机 `shasum -a 256 -c SHA256SUMS.txt` 校验，确保 15:00 清盘前全量安全落本机） |

## 12/17 11:00 进容器后复制即跑

```bash
export CEPH_ROOT=/ceph/hearthstone-h20   # 按实际 ceph 挂载路径修改
chmod +x scripts/h20/*.sh

# 1. 11:00–11:15 环境初始化与双栈验收
bash scripts/h20/00_setup_ceph.sh

# 2. 11:15–11:25 4 局 CUDA 验收 + 并发摸高（测 8/16/24 workers）
MODE=smoke bash scripts/h20/01_run_cook_hotfix_ppo.sh
MODE=bench bash scripts/h20/01_run_cook_hotfix_ppo.sh

# 3. 11:25–12:45 主厨德 5 费热修满轮续训（+10,016 局 -> 20,032 局，按 bench 结果填 WORKERS）
MODE=full WORKERS=16 bash scripts/h20/01_run_cook_hotfix_ppo.sh

# 4. 12:45–14:15 HearthPilot V6 5 费热修首轮 ExIt 贯通（6 卡组池）
DECK_MODE=focus6 ROUNDS=2 ROLLOUT_SEEDS=400 bash scripts/h20/02_run_pilot_exit_5mana.sh

# 5. 14:45–15:00 硬停机刷盘与 SHA-256 完整性锁盘
bash scripts/h20/03_sync_and_verify.sh
```
