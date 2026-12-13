# SoloStone 规则引擎与 Bridge

本目录对应 12 月 14 日瑞士轮的规则版本 `37.2.2-standard-260263-candidate1`（客户端构建号 `260263`）。Bridge 按行从标准输入接收 JSON 请求，并按行返回 JSON 响应。瑞士轮运行文件的 SHA-256 见 [versions.json](versions.json)。

| 路径 | 内容 |
| --- | --- |
| [solostone/engine/](solostone/engine/) | SabberStoneCore 规则、卡牌脚本、随机池、录像恢复、编译期 XML |
| [solostone/sim/](solostone/sim/) | HsSim 无界面模拟器及状态规范化 |
| [solostone/plugin/](solostone/plugin/) | Bridge/HsSim 编译所需的独立 AI、投影和牌组辅助类 |
| [Bridge/](Bridge/) | V6 快照、路线预览、合法选项、搜索和录像边界处理 |
| [patches/](patches/) | r294 到 r302、到 37.2.2、再到瑞士轮 Bridge 的源码差异 |
| [fixtures/](fixtures/) | 37.2.2 的 21 项规则断言 |
| runtime/ | 冻结 Bridge、HsSim、SabberStoneCore 及 Bridge 运行配置 |
| data/catalog.sqlite | 配套卡牌索引。Bridge 使用源码中的内嵌规则定义 |

## 直接验收

在 `01_engine` 用 .NET 10 运行：

~~~powershell
@('{"command":"catalog"}', '{"command":"public_minions"}') |
    dotnet runtime/Bridge.dll |
    ForEach-Object {
        $result = $_ | ConvertFrom-Json
        if ($result.ok -ne $true) { throw $result.error }
        $result.state.cards.Count
    }
~~~

预期输出 `10772` 和 `2419`。检查实际对局用的 DLL 可运行 `Get-FileHash runtime/Bridge.dll -Algorithm SHA256`，其冻结指纹以 `141d972d` 开头。

## 从源码重建

历史构建用 .NET SDK `10.0.402` 的 Debug 配置编译 Core 和 HsSim，用 `10.0.201` 的 Release 配置编译 Bridge。目录中的两份 `global.json` 钉住相应 SDK。以下命令在 `01_engine` 执行，编译产物写入 `.build`。

~~~powershell
$compiledEngine = Join-Path $PWD '.build/engine'
$compiledBridge = Join-Path $PWD '.build/bridge'

dotnet build solostone/sim/HsSim/HsSim.csproj -c Debug -o $compiledEngine -p:Balance3702=true -p:NuGetAudit=false --disable-build-servers
if ($LASTEXITCODE -ne 0) { throw '引擎构建失败' }

Push-Location Bridge
try {
    dotnet build Bridge.csproj -c Release -o $compiledBridge "-p:EngineOutput=$compiledEngine" -p:NuGetAudit=false --disable-build-servers
    if ($LASTEXITCODE -ne 0) { throw 'Bridge 构建失败' }
} finally { Pop-Location }

dotnet run --project fixtures/Fixture.csproj "-p:EngineOutput=$compiledEngine" -p:NuGetAudit=false -- latest
if ($LASTEXITCODE -ne 0) { throw '版本断言未通过' }
~~~

`Balance3702=true` 启用冻结版用到的平衡表。使用已冻结的 Core/HsSim 时，可进入 `Bridge` 单独编译，`EngineOutput` 默认指向 `../runtime`。离线构建 Core 需要 NuGet 缓存中的 `NETStandard.Library.Ref` 2.1.0，或用 `-p:RestoreSources=<本地包源路径>` 指向提供该包的目录。

历史 Bridge 初次构建的 SHA-256 为 `0f06049b…`。归档把 PE 内 RSDS 调试符号提示的 98 字节绝对路径改为 `Bridge.pdb`，其余字节填零，得到瑞士轮的 `141d972d…`。本目录的相对路径工程复建同一套规则和接口，编译指纹会受源码路径、调试信息及工具链影响。使用 `runtime/` 可按指纹复走比赛。

## 本次重建结果

离线重编译的 SabberStoneCore 与瑞士轮 DLL 逐字节一致，21 项规则断言全部通过。重新编译的 HsSim 和 Bridge 带有新路径对应的调试元数据。两套运行文件在同一固定种子的对局起手、合法动作、卡表查询和严格路线预览中返回了完全相同的 9 条 JSON 响应。预览后正式局面保持原值。

五份补丁分别在对应阶段的 C# 源上通过了 git apply --check。需要复查历史阶段时，先把对照源码的 CRLF 统一为 LF。当前源码保留冻结构建的原始文件字节，Git 属性阻止自动改写行尾。
## 来源和验证范围

- 项目基于 SoloStone `9b69bb59c9a1e25f5afbcae04f841f633087e263`。12 月 12 日的修复审查从 `25f68a7a0847dbd371525d068ed98b067460e412` 取了绞藤和预兆的目标筛选，录像恢复和随机记录继续沿用本地实现。 [本地集成基准](https://github.com/KeyStarr/SoloStone/commit/9b69bb59c9a1e25f5afbcae04f841f633087e263) · [上游审查提交](https://github.com/KeyStarr/SoloStone/commit/25f68a7a0847dbd371525d068ed98b067460e412) · [上游 v0.6.0](https://github.com/KeyStarr/SoloStone/releases/tag/v0.6.0)
- SoloStone 的规则引擎源自 SabberStone。本目录保留原作者版权、许可、上游的额外许可说明及卡牌事实归属。 [上游公告](solostone/NOTICE) · [SoloStone 许可](solostone/LICENSE) · [SabberStone 许可](solostone/engine/LICENSE) · [额外许可](solostone/LICENSE-ADDITIONAL-PERMISSION.md) · [SabberStone 上游](https://github.com/HearthSim/SabberStone)
- 本目录覆盖能由 HsSim 和 Bridge 调用的无界面引擎。Unity 插件的游戏集成层与安装器有独立入口。已验证 37.2.2 定点、标准卡表查询及一部分有公开证据的录像窗口。精确客户端构建 260263 的完整回放库尚未验收，部分跨区暂存、费用叠加和缺失录像候选仍待核对。
- 瑞士轮冻结 Bridge 来自 `mask-v2`。相邻的 `next/rollout-adapter` 与 `treant` 有使用独立构建的实验，按各自指纹识别。 [逐项变更](变更.md)
