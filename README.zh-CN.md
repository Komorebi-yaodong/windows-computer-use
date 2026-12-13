# Windows Computer Use

<p align="center">
  <a href="README.md">English</a> |
  <strong>简体中文</strong> |
  <a href="README.ja.md">日本語</a> |
  <a href="README.fr.md">Français</a> |
  <a href="README.de.md">Deutsch</a>
</p>

> **轻量、精准、不爆上下文的 Windows 原生桌面自动化 MCP 引擎**  
> 默认零开销纯粹控电脑；需要录教程 / 出操作手册时，按需一键开启拟人录屏、标注截图、配音与 Word SOP 导出。

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![CI](https://github.com/gongzhang9396-ui/windows-computer-use/actions/workflows/ci.yml/badge.svg)](https://github.com/gongzhang9396-ui/windows-computer-use/actions/workflows/ci.yml)
[![Platform Windows](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?logo=windows&logoColor=white)](src/win_cu)
[![MCP Ready](https://img.shields.io/badge/Protocol-MCP-10B981)](src/win_cu/mcp_server.py)
[![Tests](https://img.shields.io/badge/Tests-56%20Passed-22C55E)](tests/)
[![Release](https://img.shields.io/badge/Release-v0.6.0-6366F1)](https://github.com/gongzhang9396-ui/windows-computer-use/releases/tag/v0.6.0)
[![License MIT](https://img.shields.io/badge/License-MIT-F59E0B)](LICENSE)
[![Glama MCP Server](https://glama.ai/mcp/servers/gongzhang9396-ui/windows-computer-use/badges/score.svg)](https://glama.ai/mcp/servers/gongzhang9396-ui/windows-computer-use)

---

## 15 秒全能力实机演示（日常 UIA 软件 + 零 UIA 虚幻引擎 UE 5.5）

下方为 **100% 实机自主运行录制 + 实时 `cua` 指令 HUD** —— **46 框原生 UIA 控件编号 → 1 轮 REPL 跨软件运算写中文 → 1.4 ms 系统弹窗秒拦截 → 零控件 UE 5.5 实时改 3D 场景、编译蓝图、纯 Pillow 图标进游戏与相对鼠标开火**：

![15 秒全能力实机演示](https://github.com/gongzhang9396-ui/windows-computer-use/releases/download/v0.5.0/03_ultimate_fusion.webp)

| 1. 46 框原生 UIA 编号跨应用 & 弹窗拦截 | 2. 零 UIA 虚幻引擎 UE 5.5 实时 3D 场景编辑 |
| :---: | :---: |
| ![原生 46 框 UIA Set-of-Marks](docs/assets/00_uia_som_46boxes.jpg) | ![UE 5.5 运输船 3D 场景](docs/assets/01_ue5_cf_transport_ship.jpg) |
| **3. 纯 GUI 蓝图节点拖拽连线与编译** | **4. 纯 Pillow 图标进游戏 + 相对鼠标 PIE 实战** |
| ![UE 5.5 蓝图节点连线](docs/assets/02_ue5_blueprint_wired.jpg) | ![UE 5.5 PIE 实战](docs/assets/03_ue5_pie_battle.jpg) |

> 更多分场景动图与中英文配音视频见 [Release v0.5.0](https://github.com/gongzhang9396-ui/windows-computer-use/releases/tag/v0.5.0) · 可运行示例代码见 👉 [`examples/ue5-and-everyday-apps/`](examples/ue5-and-everyday-apps/)

---

## 为什么做这一套？核心优势对比

市面上很多 Computer Use 方案靠「每点一下就发一张整屏高清图给大模型猜像素坐标」，面对 **Unreal Engine 5 / Blender / CAD / Office / 剪映** 这类重型 Windows 桌面软件，往往 10 步就爆上下文、高分屏点偏、中文输不进去、慢到没法用。

**`windows-computer-use` 针对 Windows 原生软件做了深度工程优化：**

1. **视觉 + 语义双定位（绝不盲猜像素）**
   - **Per-Monitor DPI Aware V2 + 防悬浮 Tooltip 漂移 + 无状态坐标空间（`v0.4.0`）**：根治 Windows 125% / 150% 缩放偏移、7px 窗口阴影错位及悬停 Tooltip 撑大截图区引发的坐标漂移；提供显式 `space="window"|"desktop"|"px"` 与 `click_px`/`drag_px` 绝对像素接口，所有 `TextMatch` 同时携带 `screen_center` 与 `window_norm_center`。
   - **缓存加速 + 自适应零 UIA 探测（`UIAutomationCore.dll`）**：自动剪枝 WPF / Electron 冗余节点、穿透同进程弹窗与右键菜单；对连续 2 次全窗返回 0 元素的自绘 GPU 窗口（如 UE / Blender / Unity）**自动学习跳过主窗 UIA**（单步省 100–300 ms，零软件名硬编码），同时保留原生文件对话框扫描。
   - **原生 WinRT 中文 OCR + 深色放大兜底（`v0.4.0`）+ 零 OpenCV 图标模板匹配（`v0.5.0`）**：`desktop_find_text` / `desktop_click_text` / `desktop_wait_text` 本地找字点击**零图像 Token 消耗**（未命中自动 2.5×–3.0× 高对比/分块重扫）；针对无文字纯图标按钮（▶/■/`+`/工具栏图标），`cua.find_icon` / `cua.click_icon` / `cua.crop_template` 支持 `cv2 → numpy → 纯 Pillow` 自动降级 ZNCC 匹配（`400×100` ROI 约 28 ms，零新增依赖）。
2. **DeepSeek 风格持久化代码执行（`desktop_run_code`）+ `v0.5.0` 通用稳健与极速原语**
   - 把 `cua` 对象注入持久 Python REPL，支持循环、条件判断、状态等待、多软件切换，**把原本 20 轮 LLM 往返压缩成 1 轮调用**；配合 `inspect()` 按需投影少量关键文本/ROI 截图，彻底告别上下文爆炸。
   - **焦点强校验 + 安全唤醒防渲染脱节（`v0.5.1`）+ 零 OCR 弹窗防护**：唤醒最小化/离屏窗口时优先发 `WM_SYSCOMMAND(SC_RESTORE)`（模拟点击任务栏图标，避免直接 `ShowWindow` 导致微信 4 等 Qt5+D3D 双层托盘软件外框与子渲染层空间脱节），唤醒后自动检测可见子渲染层是否仍停在 `< -10000` 并上报 `RENDER_DESYNC`；同时强制校验真实前台句柄（被遮挡回报 `covered_by_title`）、安全 `WM_CLOSE` 关窗，以及无弹窗时仅 **~1.4 ms（0 OCR / 0 截图）** 的 `handle_modal()`。
   - **零 COM 探测自动 UIA 降级（`v0.5.1`）**：对 `Qt515*QWindow*`、带分层 D3D 子窗的 Qt5 壳、Qt5 内嵌 `Chrome_WidgetWin_0` 以及 `UnrealWindow`/`GHOST_WindowClass`/`UnityWndClass` 等零 UIA 自绘引擎在**第 0 次即直接跳过深度 UIA COM 遍历**（避免戳坏 Qt5 焦点/COM 状态），无缝降级到 WinRT OCR + `click_px`/图标匹配，同时完整保留系统 `#32770` 对话框扫描。
   - **`~20 ms` 极速抓屏 + 局部区域等待 + 纯 Win32 相对鼠标（`v0.5.0`）**：`cua.observe(include_uia=False, include_ocr="never")` 1920×1040 实测仅 **~20.6 ms**（带 `.jpg` 落盘 ~30.1 ms）；`cua.wait_region_change()` / `cua.wait_region_settle()` 全面替代 `sleep()` 且不受任务栏跳动干扰；`cua.mouse_move_rel(dx, dy)` 以纯 Win32 `MOUSEEVENTF_MOVE` 支持 3D 视口旋转、CAD 轨道、游戏与远程桌面相对指针。
   - 报错时自动逆序释放按住的键鼠状态，并内置物理 Kill-Switch（鼠标甩左上角 / `Pause` / `Ctrl+Alt+Shift+Q`）随时人工接管。
3. **完整中文 & Unicode 输入**：`SendInput(KEYEVENTF_UNICODE)` + 剪贴板快照无损粘贴，长路径与中文参数稳定落盘不乱码。
4. **严格分层：默认纯粹控电脑，出片能力按需开关**
   - 日常调用 `desktop_click` / `desktop_type` / `desktop_run_code` **零录屏、零配音、零减速**，全速直达目标。
   - 只有显式开启 `desktop_demo(action="start", ...)` 时才启用拟人贝塞尔光标、StackShot 红框序号图、ffmpeg `1920×1040@30fps` 录屏、Word SOP 手册（`manual.docx`）、单行 ≤24 字 ASS/SRT 字幕与可选的语音合成/人声 EQ；且每个输出项均为独立布尔开关（`record_video`、`tts_voice`、`build_docx`、`mux_audio`、`burn_subtitles`）。

---

## 操作快慢实测（真实基准数据）

在 Windows 10/11（`1920×1040`）上覆盖日常原生 UIA 软件（计算器、记事本、VS Code、Chrome）与零 UIA 自绘 GPU 引擎（**Unreal Engine 5.5**、**Blender**）的实测基准：

| 场景 / 阶段 | 纯 GUI 实测时长 | 说明 |
|---|---:|---|
| 极速抓屏 `observe(include_uia=False, include_ocr="never")` | **~20.6 ms**（内存）/ **~30.1 ms**（`.jpg`） | 线程复用 `mss` + 惰性编码（`1920×1040`） |
| 零 OCR 弹窗防护 `handle_modal()`（空闲 / 拦截） | **~1.4 ms**（无弹窗）/ **~285 ms**（关闭） | 纯 Win32 模态探测（无弹窗时 0 OCR / 0 截图） |
| 纯 Pillow 图标模板匹配（`400×100` ROI，`28×28` 图标） | **~28.0 ms** | 零 OpenCV / NumPy 依赖；局部帧差 `compute_frame_mad` 仅 **~0.32 ms** |
| 单次 UIA 语义检索 / WinRT 中文 OCR 定位 | **~50 – 350 ms** | 局部 ROI 裁剪，零整屏大图 Token |
| 日常跨应用协同（计算器运算 + 记事本中文输入 + 保存弹窗拦截） | **约 11 秒**（1 轮 REPL） | 46 框 UIA Set-of-Marks + `strict=True` 强切窗 + 零乱码 Unicode |
| 零 UIA 压测：UE 5.5 批量配置 14 个 3D Actor（近 100 个数值框） | **69 秒**（1 轮持久代码） | 深色 Slate GPU 界面（`UIA = 0`），含蓝图连线编译与 PIE 实机试玩 |

---

## 工具列表（16 个 MCP Tools）

- **窗口与感知**：`desktop_windows`、`desktop_observe`（SoM 标注 / ROI 1:1 缩放 / 0..1000 网格 / 帧差去重）
- **零图语义定位**：`desktop_find_text`、`desktop_click_text`、`desktop_wait_text`
- **精准交互**：`desktop_click`、`desktop_type`、`desktop_hotkey`、`desktop_drag`、`desktop_scroll`、`desktop_batch`、`desktop_wait`、`desktop_clipboard`
- **长流程编排**：`desktop_run_code`、`desktop_reset`
- **按需录制 / 出片（默认关闭）**：`desktop_demo`（`start` / `step` / `caption` / `narrate` / `stop` / `status`）

---

## 快速开始

### 在日常 Chrome / Edge 中使用后台标签页

如果希望 AI 复用已登录的账号，同时自己继续浏览或打字，请先按下方方式 B 安装当前源码。在仓库目录运行 `.\.venv\Scripts\win-cu-desktop.exe --browser-install chrome`，Edge 用户将最后一个参数换成 `edge`。在浏览器扩展管理页加载命令输出的目录，点击扩展图标连接。看到 `ON` 后即可在 `desktop_run_code` 里调用 `cua.browser.open(url)`。

AI 新建的后台页会自动归入紫色的 **`WinCU`** 标签页分组，并带有细边框与顶部状态条，方便随时切入围观；拖动标签页移出分组、在页面内点击/打字、按 `Esc` 或点“接管此页”即可永久收回控制权，再次点击扩展图标可断开全部页面。详见[安装、示例与限制](docs/browser.md)。

### 方式 A：`uvx` 零克隆一键启动（推荐）

如果你的 Windows 10/11 已安装 [`uv`](https://docs.astral.sh/uv/)，无需手动 `git clone` 和建虚拟环境，直接在 MCP 客户端（Antigravity / Claude Desktop / Cursor / VS Code）里粘贴即可：

```json
{
  "mcpServers": {
    "windows-computer-use": {
      "command": "uvx",
      "args": [
        "--from",
        "git+https://github.com/gongzhang9396-ui/windows-computer-use",
        "windows-computer-use"
      ],
      "env": {
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1"
      }
    }
  }
}
```

### 方式 B：本地源码安装（`pip`，Windows 10/11 + Python 3.11+）

```powershell
git clone https://github.com/gongzhang9396-ui/windows-computer-use.git
cd windows-computer-use

python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 仅安装核心桌面控制能力（推荐日常使用）
pip install -e .

# 可选：Word 图文手册导出 (.docx) 与 Windows 托盘桌面服务
pip install -e ".[demo,desktop]"
```

> 如需录屏、无 TTS 自动烧录字幕或混音出片，请确保系统 PATH 中已安装 `ffmpeg`（例如 `winget install Gyan.FFmpeg`）。

### 方式 C：Windows 桌面托盘安装版（v0.6）

支持打包成单个 Windows EXE 安装包，同时兼容 **Antigravity（反重力）**、**WorkBuddy** 和 **DeepSeek Harness**，安装时可多选，安装后也可随时在系统托盘切换接入设置。目标电脑无需预装 Python 或源码；托盘可控制服务启停与退出，各 MCP 连接 Python 状态隔离，桌面控制权独占至 `desktop_reset` 或断开。

详见[跨电脑部署与安装说明](docs/desktop-install.md)。精简包不包含 `ffmpeg`、语音模型与 Word 导出依赖。

### 客户端专项接入

#### DeepSeek Harness

通过官方 `@deepseek-ai/dsh-mcp-client` 接入，完整保留全部 16 个工具。安装本项目到 `.venv` 后一键生成本机 patch：

```powershell
.\.venv\Scripts\python.exe -m win_cu.dsh_config --output dsh.local.patch.yml
npx --yes @deepseek-ai/dsh web --patch ./dsh.local.patch.yml
```

详见 [Harness 接入指南](docs/deepseek-harness.md) 和 [兼容性改造计划](docs/dsh-compatibility-plan.md)。本项目的 `cua` 是同步 Python API；支持标准 MCP 错误、串行执行和协作取消，截图需要模型支持图像输入。

#### WorkBuddy

安装本项目到 `.venv` 后，生成 WorkBuddy 的本地 stdio MCP 配置：

```powershell
.\.venv\Scripts\python.exe -m win_cu.workbuddy_config --output workbuddy.local.mcp.json
```

将生成的服务条目加入 WorkBuddy 自定义 MCP 配置，并在本地任务中启用。支持 `--image-mode text` 纯文本模式（适配不支持识图的模型）、20 秒默认 Python 执行预算和保留其他服务的配置合并。详见 [WorkBuddy 接入指南及验证记录](docs/workbuddy.md)。

> **WorkBuddy 使用提示**：如果在 WorkBuddy 中遇到**无法移动鼠标或无法打开本机文件**，将 WorkBuddy 里的**沙箱关闭**即可恢复正常。

参考 [`plugin/mcp_config.json`](plugin/mcp_config.json)，在 MCP 客户端中指向本地虚拟环境：

```json
{
  "mcpServers": {
    "windows-computer-use": {
      "command": "你的虚拟环境路径\\.venv\\Scripts\\python.exe",
      "args": ["-m", "win_cu.mcp_server"],
      "env": {
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1"
      }
    }
  }
}
```

### Glama MCP 目录页面

`windows-computer-use` 已收录于 **[Glama MCP Server Directory](https://glama.ai/mcp/servers/gongzhang9396-ui/windows-computer-use)**，你可以在线查看工具列表与评分，并通过 [Glama MCP Inspector](https://glama.ai/mcp/inspector) 预览服务信息：

<a href="https://glama.ai/mcp/servers/gongzhang9396-ui/windows-computer-use">
  <img width="380" height="200" src="https://glama.ai/mcp/servers/gongzhang9396-ui/windows-computer-use/badges/card.svg" alt="windows-computer-use MCP server" />
</a>

### 3. （可选）配置本地 TTS 密钥（严禁写入仓库）

仅当你希望在 `desktop_demo` 模式下使用语音配音或声音克隆时，通过环境变量或用户主目录本地配置文件提供密钥（**不会提交到 Git**）：

- 方式 A：设置环境变量 `MIMO_API_KEY`
- 方式 B：在 `%USERPROFILE%\.win_cu_secrets.json` 中写入：
  ```json
  {
    "mimo_api_key": "YOUR_API_KEY_HERE",
    "default_voice_ref": "C:\\path\\to\\your_reference_voice.wav"
  }
  ```

### 4. 运行单元测试

```powershell
python -m unittest discover -s tests -v
```

---

## 目录结构

```text
windows-computer-use/
├── src/win_cu/               # 核心引擎（Win32 DPI / UIA / WinRT OCR / 持久代码执行 / 可选 Demo 录制）
├── plugin/                   # Antigravity / MCP 插件清单、规则与 Skill 定义
├── tests/                    # 27 项核心 + 9 项 Harness + 11 项 WorkBuddy + 9 项安装版测试（GitHub Actions CI 自动验证）
├── .github/                  # Windows/Linux CI 工作流与 PR/Issue 模板
├── CONTRIBUTING.md           # 开源贡献与本地开发指南
├── benchmarks/               # 原生 UIA Set-of-Marks OCR 基准测试图
├── docs/assets/              # README 实机展示截图（UIA SoM + UE 5.5 + Blender）
├── examples/
│   └── ue5-and-everyday-apps/# 日常软件弹窗防护 & 零 UIA 虚幻引擎 UE 5.5 纯 GUI 示例
└── pyproject.toml
```

---

## 安全与边界说明

- **严禁绕过权限**：遇到提权窗口（UAC / UIPI）时自动上报 `ADMIN_UIPI_BLOCKED`，绝不绕过系统安全边界。
- **零密钥入库**：仓库不包含任何 API Key、私密凭据、个人录音或内部服务域名。
- **适用边界**：极擅长桌面软件表单、菜单、工具流、跨软件协同、3D 引擎与配合捕捉（Snapping）的交互操作；不适用于纯像素级自由手绘精修。

---

## 参与贡献

欢迎提交 Issue 或 Pull Request！Fork 本仓库后新建分支修改代码，在本地跑通 `python -m unittest discover -s tests -v` 后即可向 `main` 发起 PR（每次 PR 会自动运行 Windows 单元测试与 Linux MCP Schema 检查）。详见 [CONTRIBUTING.md](CONTRIBUTING.md)。

---

## 致谢与参考项目

特别感谢 **[LINUX DO](https://linux.do)** 社区在 AI 与开源工具方向的交流启发与分享，同时感谢以下在架构设计、视觉定位与演示标注方面提供重要参考的开源项目与基础生态：

- **[deepseek-ai/deepseek-harness (`cua-mcp`)](https://github.com/deepseek-ai/deepseek-harness)**：核心启发了 `desktop_run_code` 的持久化 Python 会话驱动、`inspect()` 按需上下文投影，以及异常时按反序自动释放持键状态的设计。
- **[orakulzero/agy-computer-use](https://github.com/orakulzero/agy-computer-use)** & **[CursorTouch/Windows-MCP](https://github.com/CursorTouch/Windows-MCP)**：为 Windows 原生 UIA + Set-of-Marks 定位及轻量级 MCP Server 桥接提供了宝贵思路。
- **[microsoft/UFO](https://github.com/microsoft/UFO)** & **[microsoft/OmniParser](https://github.com/microsoft/OmniParser)**：在 Windows GUI Agent 分层架构、UIA 节点剪枝以及无 UIA 画面视觉定位方向提供了重要参考。
- **[rubenitx/stackshot](https://github.com/rubenitx/stackshot)**：启发了按需演示模式中红框高亮 + 自动递增步骤编号的教程截图标注风格。
- **核心开源基础组件**：[Model Context Protocol (`mcp`)](https://github.com/modelcontextprotocol/python-sdk)、[`mss`](https://github.com/BoboTiG/python-mss)、[Pillow](https://github.com/python-pillow/Pillow)、[`comtypes`](https://github.com/enthought/comtypes)、[`pywinrt`](https://github.com/pywinrt/pywinrt)、[`python-docx`](https://github.com/python-openxml/python-docx) 与 [FFmpeg](https://ffmpeg.org/)。
