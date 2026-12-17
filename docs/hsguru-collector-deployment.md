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

## 3. GitHub Actions 定时任务：托管 runner 抓不到列表，因此不启用 cron

2026-12-17 16:18（上海）在出站不受限的云端环境复测：

| 地址 | 结果 |
|---|---|
| `www.hsguru.com/replays?format=2&rank=top_legend&period=patch_37.2.2` | HTTP 403，`cf-mitigated: challenge` |
| `api.hsguru.com/replays?format=2` | HTTP 403，`cf-mitigated: challenge` |
| `hsreplay.net/robots.txt` 与 `/api/v1/live/replay_feed/` | HTTP 403，`cf-mitigated: challenge` |
| Firestone `patches.json` | HTTP 200。最新构筑补丁仍是 **37.2.2 / build 260263**（2026-12-10） |
| Firestone 标准传说卡组统计 CDN | HTTP 200，约 4.2 MB，`reviewId` / `replayKey` / `buildNumber` 出现次数都是 0 |

GitHub 托管 runner 与这台云主机同属机房出口。列表接口在这里已经被 Cloudflare 拦住，所以没有把会稳定失败的 cron 放进 `.github/workflows/`。`docs/workflows/hsguru-replay-collector.yml.example` 仍只是草案。

Firestone 单局下载在已经拿到 `reviewId` 时仍然可用。新局列表要靠能打开 HSGuru 的普通浏览器，把当页 JSON/HTML 放进收集目录。

## 4. 增量同步到 GitHub Release（不进代码分支）

`scripts/publish_replay_release.py` 只打包收集目录里尚未发布的 `source.xml` 与 `review.json`，上传到长期 prerelease 标签 `replays-standard` 的附件。标签指向收集器提交，用来挂资产；回放压缩包不进入 `codex/research` 或本功能分支的文件树。发布时使用 `--latest=false`，避免盖掉 `v0.1-research` 的 Latest 标记。

本机先看会上传多少条，不打到 GitHub：

```bash
python3 -B scripts/publish_replay_release.py \
  --output-dir .work/hsguru-daemon/output \
  --dry-run
```

## 5. Mac 定时抓取并推送

在能登录 GitHub 的 Mac 上（`gh auth login`，账号需能给本仓库创建 Release）：

```bash
cd /path/to/HearthstoneAI-Research
git fetch origin cursor/hsguru-replay-collector
git switch cursor/hsguru-replay-collector
mkdir -p .work/hsguru-daemon/listings .work/hsguru-daemon/output
chmod +x scripts/macos_hsguru_sync.sh
# 可选：把浏览器导出的 HSGuru 列表 json/html 放进 .work/hsguru-daemon/listings
scripts/macos_hsguru_sync.sh
```

验证：脚本打印的 JSON 里 `status` 为 `nothing_new`（目录里没有新 XML）或 `published`（并带 `release_url`）。发布成功后打开 `https://github.com/KeineAhnungLi/HearthstoneAI-Research/releases/tag/replays-standard`，应看到 `standard-时间戳.tar.gz` 与同名 `.manifest.json`，代码分支的 `git status` 不出现这些压缩包。

每 6 小时跑一次的 launchd 模板在 `docs/macos/com.hearthstoneai.hsguru-replay-sync.plist.example`。把其中的 `REPLACE_REPO_ROOT` 换成仓库绝对路径后：

```bash
cp docs/macos/com.hearthstoneai.hsguru-replay-sync.plist.example \
  "$HOME/Library/LaunchAgents/com.hearthstoneai.hsguru-replay-sync.plist"
# 编辑 plist，替换 REPLACE_REPO_ROOT
launchctl bootout "gui/$(id -u)/com.hearthstoneai.hsguru-replay-sync" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/com.hearthstoneai.hsguru-replay-sync.plist"
launchctl kickstart -k "gui/$(id -u)/com.hearthstoneai.hsguru-replay-sync"
```

日志在 `.work/hsguru-daemon/launchd.out.log` 与 `launchd.err.log`。直接探测若再次得到 Cloudflare 403，这一轮不会上传空包。
