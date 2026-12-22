# QuantPilot AI 2.1 · Windows x64 验收与 SmartScreen 指南

**当前只提供未签名的内部测试包。PR-13 已在 Windows x64 自动安装测试（PR #100，运行 `51153761655`）实测通过 `exe_icon_matches_build: true`、`exe_metadata_matches_build: true`、`installer_unsigned: true` 与 `exe_unsigned: true`；人工桌面验收仍待完成。** 未配置可信的 Windows 代码签名证书，不能公开发行。

## 已核对的 Windows 构建记录

下表链接指向各次 Windows x64 任务。四次 Windows 任务均成功，同批 macOS 任务均已取消，不能据此认定跨平台打包全部通过。

| Windows 任务 | 首次观测到本地服务子进程 | 强制结束桌面后观测到退出 | 3 秒后残留 | 安装后图标匹配 |
| --- | ---: | ---: | ---: | --- |
| [#87](https://github.com/curtainchris233-hub/QuantPilot-AI/actions/runs/51083760903/job/157736583827) | 未测 | 未测 | 未测 | 未测 |
| [#88](https://github.com/curtainchris233-hub/QuantPilot-AI/actions/runs/51086839526/job/157747051284) | 270 ms | 123 ms | 0 | 否 |
| [#89](https://github.com/curtainchris233-hub/QuantPilot-AI/actions/runs/51100471268/job/157795041692) | 264 ms | 121 ms | 0 | 否 |
| [#92](https://github.com/curtainchris233-hub/QuantPilot-AI/actions/runs/51119720182/job/157862825762) | 514 ms | 123 ms | 0 | 否 |
| [#100](https://github.com/curtainchris233-hub/QuantPilot-AI/actions/runs/51153761655/job/157981864139) | 295 ms | 154 ms | 0 | **是** |

- #87 验证了 Windows 打包和默认数据路径。未显式指定数据目录且 `LOCALAPPDATA` 可用时，研究数据保存在 `%LOCALAPPDATA%\QuantPilot AI`。旧漫游目录只读探测，不自动迁移或删除。后续安装测试指定独立临时数据目录，因此默认路径的证据来自桌面测试。
- #88、#89、#92 的 `windows-smoke-report.json` 都记录了 `self_check_ok: true`。本地服务自检覆盖 lxml、Polars 和 skfolio。NSIS 静默安装到含空格的路径成功，启动后按路径和父进程确认子进程。静默卸载移除了程序和本地服务，用户目录的测试文件内容保持原样。未使用真实账户数据。
- #88 和 #89 的 `startup_ms` 为 264–270 ms，#92 为 514 ms。三次 `startup_complete_logged` 均为 `false`，只能确认进程出现，无法推断首屏可操作时间或服务就绪时间。
- 只强制结束 Electron 父进程，三次 `orphan_exit_ms` 为 121–123 ms，`orphan_count_after_3s: 0`。本地服务监测父进程和标准输入，Win32 Job Object 在服务退出时负责回收已绑定的计算进程。此测试统计指定路径的服务进程，未单独验证负载下每个计算进程的退出耗时。
- [#89 的 Windows 密钥保护修复](https://github.com/curtainchris233-hub/QuantPilot-AI/pull/89)在新建 `vault.key` 时即设置仅所有者可读写、禁止继承的 Win32 访问控制列表（DACL），然后才写入密钥。该结论来自[创建逻辑](../../backend/trading/vault.py)，安装报告未检查存量文件权限。

## PR-13 的判定条件

[桌面依赖](../../desktop/package.json)锁定 electron-builder 26.18.0，[打包配置](../../desktop/build/electron-builder.yml)使用该版本内置的 `resedit`。原先 `signAndEditExecutable: false` 同时跳过图标和版本资源。现在 `win.signAndEditExecutable: true` 允许写入 `build/icon.ico`、产品名称、文件描述和版本，`win.signExecutable: false` 单独禁止主程序和 NSIS 签名。保留 `verifyUpdateCodeSignature: true` 与构建环境的 `CSC_IDENTITY_AUTO_DISCOVERY=false`。

- 构建渠道固定为 `build_channel: INTERNAL_TEST_BUILD`、`build_channel_label: 内部测试包`、`signed: false`、`auto_update_enabled: false`。安装器和压缩包文件名均带 `INTERNAL_TEST_BUILD`。禁止自动发布。
- 本地 Windows x64 用 Electron 35.7.5 构建了桌面外壳。7 个图标资源与源文件逐帧字节一致，产品名和文件描述均为 `QuantPilot AI`，文件版本与桌面包版本一致。PowerShell 5.1 和 7 均能区分新图标与原版 Electron 图标。
- 对该外壳生成的 NSIS 安装包做了解包核对，主程序和 `app.asar` 的 SHA-256 均与打包前一致。安装器、卸载器和主程序的系统签名状态均为 `NotSigned`。此处未装入前端与本地研究服务，未执行安装。
- [构建前检查](../../desktop/scripts/windows_build_check.mjs)检查 16、24、32、48、64、128、256 像素的源图标及配置。[安装测试](../../desktop/scripts/windows_smoke_verify.ps1)从安装目录的 `QuantPilot AI.exe` 提取系统选用的图标，与源图标同尺寸图像逐像素比较。旧报告即使 `exe_icon_matches_build: false` 也能通过。
- **PR #100 已实测通过**：`quantpilot-desktop-windows-x64-smoke-report`（运行 `51153761655`）记录 `passed: true`、`exe_icon_extracted_ok: true`、`exe_icon_matches_build: true`（`32x32 pixels compared with build/icon.ico`）、`exe_metadata_matches_build: true`、`installer_unsigned: true`、`exe_unsigned: true`、`startup_ms: 295`、`orphan_exit_ms: 154`、`orphan_count_after_3s: 0`、`uninstall_ok: true`、`userdata_preserved_after_uninstall: true`，两份日志均 0 error / 0 warning。同批 [macOS ARM64 打包任务](https://github.com/curtainchris233-hub/QuantPilot-AI/actions/runs/51153761655/job/157981864148) 亦通过（`18m7s`）。

## 遇到 SmartScreen 提示时

未签名文件无法证明发布者身份，新版本可能显示“Windows 已保护你的电脑”、未知发布者或被组织策略阻止。请停止运行，保留提示，核对内部构建来源、版本、文件名和同一可信任务提供的 `SHA256SUMS.txt`。摘要一致只能确认文件与该记录相符。来源存疑、摘要不符或系统阻止时，交由发布负责人复核。不要关闭防护、解除文件阻止或绕过提示。

微软会评估文件及发布者信誉。即使将来有有效的 OV、EV 或 Azure 签名，新版本仍可能出现提示。参见[微软的 SmartScreen 信誉说明](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation)。

## 将来启用可信签名

1. 先确定获批的发布者身份和签名方式。在隔离的 Windows 签名环境准备 [Windows SDK SignTool](https://learn.microsoft.com/en-us/windows/win32/seccrypto/signtool)。内部打包任务不接收签名凭据。
2. 选择一种方式配置。证书、密码和 Azure 配置都留在受保护的发布环境，禁止写入仓库、日志或构建产物。
   - **EV / OV** 使用颁发机构认可的硬件或托管密钥。仅当机构允许使用本地 PFX 时，才由安全环境注入 `WIN_CSC_LINK`（本地证书文件路径）及 `WIN_CSC_KEY_PASSWORD`。硬件密钥不可导出，需按提供方要求接入证书存储或签名服务。预演中 `/p` 仅展示变量名，正式接入须防止密码经进程参数或日志泄露。
   - **Azure Trusted Signing（现称 Artifact Signing）** 按[微软接入说明](https://learn.microsoft.com/en-us/azure/artifact-signing/how-to-signing-integrations)完成身份验证，准备公开信任的证书配置和已有签名授权的工作负载身份。安装匹配架构的客户端，将 `AZURE_TRUSTED_SIGNING_DLIB_PATH` 指向签名插件，`AZURE_TRUSTED_SIGNING_METADATA_PATH` 指向仓库外包含 `Endpoint`、`CodeSigningAccountName`、`CertificateProfileName` 的 JSON 文件。
3. 从仓库根目录预演。可用 `-TimestampUrl` 指定经批准的 HTTPS 时间戳地址。未配置时展示两个备选方案。脚本只检查环境变量是否存在，不读写目标、加载证书或访问签名服务。

   ```powershell
   pwsh -NoProfile -File desktop/scripts/sign_windows.ps1 -DryRun -TargetPath "demo.exe"
   ```

4. 目前[签名脚本](../../desktop/scripts/sign_windows.ps1)仅支持预演。即使配置完整，去掉 `-DryRun` 也会返回非零退出码。正式接入需另行评审并实现受保护的签名步骤，拒绝缺失、冲突或无效的配置。先完成图标与版本写入，再签署项目自有程序、卸载器和最终安装器，使用 SHA-256 摘要及可信时间戳。签名后重新生成文件摘要。
5. 对最终文件逐个运行预演列出的 `signtool.exe verify /pa /all /tw /v`，核对预期发布者、证书链及时间戳。警告或失败均阻止发行。再用干净设备验证真实下载、SmartScreen、安装和卸载体验。签名验收与自动更新分开审批，当前内部渠道保持不变。

## 人工桌面验收仍待完成

在干净 Windows x64 设备记录构建摘要、系统版本、显示设置及复现步骤。下列结果均需实测。

- 鼠标点击、滚轮、拖动及键盘焦点正常。不同 DPI 缩放、跨屏和断开副屏后，窗口及关键操作仍可见。检查资源管理器、开始菜单和任务栏图标。
- 手工导入脱敏券商 CSV，核对行数、金额、重复记录及错误提示。确认账户隔离，历史补录不计入前向验证，实盘自动委托保持关闭。
- 持续运行第 11 阶段（S11）影子验证，记录实际观察时长、重启恢复、资源占用与退出残留。样本不足时保留待验证结论。
