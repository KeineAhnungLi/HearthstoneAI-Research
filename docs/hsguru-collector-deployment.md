# HSGuru 标准模式回放增量收集器部署与常驻运行指南

本文档对应 `scripts/collect_hsguru_replays.py`，用于将 HSGuru / Firestone / HSReplay 公开标准模式回放安全、幂等地增量拉取到 `.work/`，并通过 `cli.py import-replay` 完成端到端校验。

> **重要边界**：
> - `www.hsguru.com/replays` 与 `api.hsguru.com/replays` 当前均部署了 Cloudflare Managed Challenge（匿名 HTTP 请求返回 `403` + `cf-mitigated: challenge`），且 `robots.txt` 声明 `Content-Signal: search=yes,ai-train=no,use=reference` 与 `Disallow: /api/*`、`Disallow: /*?*`。
> - 收集器**不绕过 Cloudflare**。触发 `403` challenge 或 `429` 时会立即熔断退出当轮，并保留断点状态。
> - Firestone 下游接口（元数据 Lambda + `xml.firestoneapp.com`）对近期公开共享的 `reviewId` 可匿名 `200` 拉取。因此推荐采用 **“本地浏览器导出列表快照 / 回环收集箱 → 常驻守护进程监听 `--listing-dir` 增量抓取与校验”** 的两阶段合规架构。

---

## 1. 快速命令参考

### 1.1 探测 `hsguru.com` 连通性与 `robots.txt`

```bash
python3 -B scripts/collect_hsguru_replays.py \
  --probe-only \
  --patch 37.2.2 \
  --rank top_legend
```

- 列表可直连时返回退出码 `0`；被 Cloudflare/鉴权拦截时返回退出码 `2` 并打印完整 HTTP 状态与 `cf-mitigated` / `robots.txt` 详情。

### 1.2 单次增量抓取 + `cli.py import-replay` 端到端校验

```bash
python3 -B scripts/collect_hsguru_replays.py \
  --listing-dir .work/hsguru-inbox \
  --output-dir .work/hsguru-replays \
  --patch 37.2.2 \
  --limit 20 \
  --delay 1.0 \
  --verify-import
```

### 1.3 常驻守护进程模式（定时轮询 `--listing-dir`）

```bash
python3 -B scripts/collect_hsguru_replays.py \
  --listing-dir .work/hsguru-inbox \
  --output-dir .work/hsguru-replays \
  --patch 37.2.2 \
  --limit 30 \
  --delay 1.5 \
  --verify-import \
  --daemon \
  --interval-minutes 30
```

- 每次轮询扫描 `.work/hsguru-inbox/` 中新增的 `.json`（兼容 `hsguru-*.json`、`listing-pages.json`、`public-links.json`）或 `.html` 文件。
- 已处理过的 `replay_id`、`sha256`、`match_key` 会写入 `.work/hsguru-replays/state.json`，后续轮询自动跳过。
- 收到 `SIGINT` / `SIGTERM` 后会在 1 秒内优雅退出，不破坏 `state.json`。

---

## 2. 本地/服务器常驻运行配置示例

### 2.1 Linux `tmux` 轻量常驻

```bash
tmux new-session -d -s hsguru-collector \
  "cd /path/to/HearthstoneAI-Research && python3 -B scripts/collect_hsguru_replays.py \
   --listing-dir .work/hsguru-inbox \
   --output-dir .work/hsguru-replays \
   --patch 37.2.2 \
   --limit 30 \
   --delay 1.5 \
   --verify-import \
   --daemon \
   --interval-minutes 30 >> .work/hsguru-replays/collector.log 2>&1"
```

### 2.2 Linux `systemd` 服务 + 定时器（推荐用于自托管宿主机）

`/etc/systemd/system/hsguru-replay-collector.service`:

```ini
[Unit]
Description=HearthstoneAI HSGuru Standard Replay Incremental Collector
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
WorkingDirectory=/opt/HearthstoneAI-Research
ExecStart=/usr/bin/python3 -B scripts/collect_hsguru_replays.py \
  --listing-dir .work/hsguru-inbox \
  --output-dir .work/hsguru-replays \
  --patch 37.2.2 \
  --limit 30 \
  --delay 1.5 \
  --verify-import
StandardOutput=append:/opt/HearthstoneAI-Research/.work/hsguru-replays/collector.log
StandardError=append:/opt/HearthstoneAI-Research/.work/hsguru-replays/collector.log
```

`/etc/systemd/system/hsguru-replay-collector.timer`:

```ini
[Unit]
Description=Run HSGuru Replay Collector every 30 minutes

[Timer]
OnBootSec=2min
OnUnitActiveSec=30min
Persistent=true

[Install]
WantedBy=timers.target
```

启用命令：

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now hsguru-replay-collector.timer
```

### 2.3 Windows PowerShell 定时任务 / 搭配本地浏览器回环箱

仓库已提供本地浏览器回环接收服务 `02_replays/code/public_replay_collector.py`（监听 `127.0.0.1:8771`）。正常浏览器访问 HSGuru 后把当页列表 JSON 提交到回环箱，指向同一目录即可由本收集器自动增量拉取和校验：

```powershell
# 终端 1：启动本地回环接收箱（仅绑定 127.0.0.1）
python -B 02_replays/code/public_replay_collector.py --output .work/hsguru-inbox --port 8771

# 终端 2：启动增量收集器常驻进程
python -B scripts/collect_hsguru_replays.py `
  --listing-dir .work/hsguru-inbox `
  --output-dir .work/hsguru-replays `
  --patch 37.2.2 `
  --limit 30 `
  --delay 1.5 `
  --verify-import `
  --daemon `
  --interval-minutes 30
```

---

## 3. GitHub Actions 定时 Workflow 草案（默认未启用）

草案文件位于 `docs/workflows/hsguru-replay-collector.yml.example`。
- 故意放在 `docs/workflows/` 而非 `.github/workflows/`，推送分支**不会**自动触发外部 cron。
- 如确需启用：
  1. 复制为 `.github/workflows/hsguru-replay-collector.yml`；
  2. 确认列表来源（推荐通过自托管 runner + 本地列表目录，或受控对象存储中的 `public-links.json` 同步给 workflow）；
  3. 仅将统计摘要上传为 Actions Artifact，**切勿**把大量原始 XML 自动提交回 Git 仓库。
