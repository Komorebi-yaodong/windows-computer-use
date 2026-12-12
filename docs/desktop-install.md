# Windows Computer Use 桌面安装版

安装版同时支持 Antigravity、WorkBuddy 和 DeepSeek Harness。安装一次，可以选择一个、多个或暂不接入客户端。目标电脑无需安装 Python 或复制源码；三种 AI 客户端及其模型配置由用户自行准备。

## 在另一台电脑安装

1. 将 `WindowsComputerUse-Setup-0.6.0-x64.exe` 复制到另一台 Windows 10/11 x64 电脑并运行。
2. 在组件页选择要接入的客户端，可多选。安装程序按现有配置目录预选，可自行更改；按当前用户安装，默认无需管理员权限。
3. 可选择创建桌面快捷方式、登录 Windows 后启动。自启动默认关闭。
4. 安装完成后启动 Windows Computer Use。右下角托盘出现图标，服务即可接入；首次使用可从托盘打开“客户端接入设置”核对配置路径。
5. 在选中的客户端刷新 MCP 或重新启动客户端，启用 `windows-computer-use`。DSH 的工具命名空间为 `windows_cu`。
6. 先请求列出窗口并读取 API 参考；一个工作流完成后调用 `desktop_reset` 释放桌面控制权。

不要复制旧电脑生成的本机路径配置。安装程序会使用新电脑的安装路径生成配置。安装目录中的两个 EXE 和 `_internal` 共享运行库必须保持完整；可以复制整个便携目录，不能只复制单个运行 EXE。

## 托盘行为

- 双击图标或选择“客户端接入设置”可增减客户端、选择实际配置文件、切换图像/纯文本模式。
- 托盘显示运行状态和当前控制方。一次只允许一个 MCP 连接控制桌面；其他连接返回 `DESKTOP_BUSY`，不会把不同任务的点击混排。
- `desktop_reset` 释放控制权；“释放当前控制权”会终止该连接的 worker、清空其 Python 状态，客户端需重新连接。
- “停止服务”断开所有 worker 并清空状态，但托盘保留，可以再次启动。
- “退出”停止服务并退出托盘。桥接进程不会自行拉起服务；要继续使用，请手动打开程序。
- 取消/停止先通过现有 MCP EOF 协作取消路径清理；原生调用阻塞时，等待 3 秒后结束 worker，Windows Job Object 同时清理它的子进程，并尽力释放已记录的持键。

应用在当前 Windows 登录会话运行，不是 Session 0 系统服务。操作桌面时需要可交互的桌面；锁屏和跨用户会话不在本版支持范围内。客户端内部也不要同时运行多个操作同一桌面的任务。在 WorkBuddy 中使用时，如遇到无法移动鼠标或无法打开本机文件，请关闭 WorkBuddy 沙箱即可正常。

## 客户端配置

程序会备份修改前的配置，只合并本项目的条目。取消接入或卸载时，仅在该条目仍与程序记录一致时移除/恢复原条目；用户后续手工修改的内容会保留。设置窗口会提示冲突；静默安装和卸载的冲突详情写入 `logs/application.log`，需手动处理残留条目。

默认探测：

| 客户端 | 配置文件候选 |
|---|---|
| Antigravity | `~/.gemini/config/mcp_config.json`；兼容已有 `antigravity-ide` / `antigravity` 子目录配置 |
| WorkBuddy | `~/.workbuddy-ai/mcp.json`；兼容已有 `~/.workbuddy/mcp.json` |
| DSH | `$DSH_HOME/cordis.patch.yml`；未设置时使用 `~/.dsh/cordis.patch.yml` |

不同版本可能使用不同路径，以客户端实际配置编辑入口为准，可在接入设置中手动指定。找不到客户端时仍可导出配置，不会替用户安装客户端或模型。

DSH 通过带标记的独立 YAML 区块合并，保留其他配置和注释。若已有旧 `windows_cu` 条目，自动合并会停止并保留原配置；请移除旧条目后再接入，或手动合并导出的 patch。旧源码模式的 MCP 进程不受新托盘管理，请在客户端替换旧条目并重连。

数据和导出配置位于 `%LOCALAPPDATA%/WindowsComputerUse`：`configs/` 保存三个客户端的配置，`logs/` 保存应用和 worker 日志，`integrations.json` 记录受管理条目。卸载保留这些数据和备份。

## 架构与边界

安装目录只保留一套运行库。`WindowsComputerUse.exe` 为托盘程序，`WinCuMcp.exe` 为 stdio 桥接器及受控 worker。桥接器通过经过认证的 Windows 命名管道连接托盘服务，不监听 TCP 端口。IPC 凭据使用当前用户 DPAPI 加密，并按登录会话区分服务实例。

每个连接使用独立 worker，因此 Python 变量、目标窗口和图像模式不会串到另一个连接。控制权跨整个工作流持有，正常用 `desktop_reset` 归还。Python 代码仍具有当前用户权限，未增加代码沙箱；IPC 认证用于区分本机服务连接，不改变原有执行权限。

精简包包含窗口管理、UIA、OCR、截图和键鼠控制；未捆绑 ffmpeg、语音模型及 python-docx。录制和导出相关工具名称保留，但依赖额外组件的功能不属于精简包验收范围。

## 从源码构建

在 Windows x64、Python 3.12 环境执行，准备 PyInstaller 和 Inno Setup 编译器：

```powershell
python -m venv .venv/package
.\.venv\package\Scripts\python.exe -m pip install -r packaging/requirements-build.txt
.\.venv\package\Scripts\python.exe -m pip install -e '.[desktop,demo]'
.\packaging\build.ps1 -ISCC 'C:\path\to\Inno Setup\ISCC.exe'
.\.venv\package\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\package\Scripts\python.exe packaging/smoke_test.py --tray
```

便携目录输出为 `dist/WindowsComputerUse/`，安装 EXE 和 SHA256 文件输出到 `dist/`。构建锁定文件记录本次验收的依赖版本；测试环境安装 demo 依赖以运行原有测试，精简包明确排除 python-docx/lxml。

`packaging/smoke_test.py` 从中文临时目录启动实际 EXE，验证 MCP 握手、中文、图像模式、真实 UIA/OCR、三个连接互斥、停止/重启和退出，不向桌面发送键鼠输入。`packaging/installer_test.py` 使用临时用户目录和安装目录验证三个组件的安装、配置合并、已安装程序运行与卸载恢复。安装测试会暂时注册本产品的卸载条目，只能在未安装本产品的测试电脑运行。

另一台电脑上的应用界面及模型驱动验收仍需现场执行。本构建未配置代码签名证书，安装文件尚未签名。OCR 使用 Windows 自带语言包；目标电脑需要安装要识别的语言对应的 OCR 组件。
