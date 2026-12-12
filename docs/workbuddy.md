# WorkBuddy 接入指南

本项目以本地 stdio MCP 服务接入 WorkBuddy，提供全部 16 个 `desktop_*` 工具。WorkBuddy 负责模型和任务编排，本服务负责 Windows 窗口、UIA、OCR、截图、键鼠输入与持久 Python 会话。

使用 Windows 10/11、Python 3.11+，在要操作的交互式 Windows 登录会话中启动服务。云端 WorkBuddy 任务不能通过本机 stdio 直接操作这台电脑。

## 安装与配置

在项目根目录使用 PowerShell：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m win_cu.workbuddy_config --output workbuddy.local.mcp.json
```

也可以使用安装后提供的 `win-cu-workbuddy-config` 命令。生成器使用当前 Python 的绝对路径，并输出 UTF-8 无 BOM JSON，支持中文、空格与 Windows 路径。`--python` 可指定另一个已安装本项目的解释器；生成器检查路径存在，但不安装或检测另一个解释器的依赖。

在 WorkBuddy 的自定义 MCP/连接器配置入口加入生成文件中的服务条目，并在目标本地任务中启用它。已有服务时合并 `mcpServers`，保留其他条目。界面入口随版本不同；官方更新日志说明 5.6.0 恢复直接编辑 `mcp.json` 的能力。若当前版本没有 JSON 编辑入口，可使用自定义服务表单，或升级到支持编辑的版本。

示例配置（替换为实际路径）：

```json
{
  "mcpServers": {
    "windows-computer-use": {
      "type": "stdio",
      "command": "C:\\work\\windows-computer-use\\.venv\\Scripts\\python.exe",
      "args": ["-m", "win_cu.mcp_server"],
      "cwd": "C:\\work\\windows-computer-use",
      "timeout": 60000,
      "env": {
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
        "WIN_CU_IMAGE_MODE": "inline",
        "WIN_CU_CODE_TIMEOUT_S": "20"
      }
    }
  }
}
```

`cwd` 字段需要 WorkBuddy 4.22.15+。配置中的 `timeout` 按官方定义是**连接超时**，不代表工具可以运行 60 秒。不要将 Harness 的 `toolCallTimeoutMs`、`insert` 等字段复制到此配置。

生成的 `*.local.mcp.json` 含本机路径，已加入 `.gitignore`。默认不覆盖已有文件；重新生成时显式加 `--force`。生成器不会自动修改 WorkBuddy 设置，也不会调整工具权限。

## 合并已有配置

从 WorkBuddy 配置编辑入口获取实际使用的 JSON 文件路径，然后生成单独的合并结果：

```powershell
.\.venv\Scripts\python.exe -m win_cu.workbuddy_config `
  --merge 'C:\path\to\existing\mcp.json' `
  --output workbuddy-merged.local.mcp.json
```

输入支持 UTF-8 和 UTF-8 BOM。其他服务与顶层字段保持不变；源文件不被写入。目标服务重名时先报错，需要更新该条目时添加 `--replace-server`。这会替换该服务的整条配置。`--force` 只允许覆盖输出文件，不能代替 `--replace-server`；输出路径也不能指向输入文件。

生成器读取标准 JSON，不接受注释、尾随逗号或重复键；解析失败时不会生成结果。不要将合并后的本机配置提交到仓库。

## 图像与纯文本模式

| 模式 | 配置 | 行为 |
|---|---|---|
| 默认图像模式 | `--image-mode inline` | 返回标准 MCP `ImageContent`，要求 WorkBuddy 的模型路由支持图像 |
| 纯文本模式 | `--image-mode text` | 保留 UIA/OCR、stdout 和 inspect 文字；省略图像并返回明确提示 |

为不支持图像输入的模型生成配置：

```powershell
.\.venv\Scripts\python.exe -m win_cu.workbuddy_config `
  --image-mode text --output workbuddy-text.local.mcp.json
```

选择其中一种配置启用。纯文本模式覆盖 `desktop_observe`、动作后的自动观察和 `desktop_run_code` 的图片输出，避免只关闭观察截图、后续点击或 `inspect(image)` 又返回图片的情况。观察仍然可以执行截图、UIA 和 OCR；此模式控制的是 MCP 返回内容，并不禁止本机截图或文件保存。

建议模型使用 `desktop_observe(include_image=False, include_ocr="true")`、`desktop_find_text`，在代码中 `inspect()` 文本、控件或识别结果。图片被省略时不能推断图片内容；复杂画布应改用支持图像输入的模型和图像模式。

环境变量在服务启动时读取。修改配置后重新连接/重启 MCP 服务，才能更新模式及工具 schema 中的默认超时。

## 执行预算与操作约定

WorkBuddy 配置生成器将 `WIN_CU_CODE_TIMEOUT_S` 设为 20 秒；这是本项目选择的默认值，用于鼓励拆分长任务，不是对 WorkBuddy 工具超时限制的推断。

- 首次调用 `desktop_run_code(get_api_reference=True)`，读取本项目的同步 Python `cua` API 和当前会话设置。客户端的内置 computer-use API 不能混用。
- 长流程分成多个短调用，变量在同一服务进程内保留。可用 `--code-timeout-s` 调整默认预算，也可在单次 `desktop_run_code(timeout_s=...)` 中覆盖；范围大于 0、最多 600 秒，实际还受客户端超时限制。
- 预算作用于 Python 代码与协作检查点；原生阻塞调用必须返回后才能中断。它不是沙箱或硬性进程终止机制，也不限制所有直接工具的运行时间。
- 单进程工具调用串行执行，支持标准 MCP 取消通知和 EOF 清理。WorkBuddy 停止按钮是否发送取消通知，需要客户端联调确认。
- 同一桌面只执行一个自动化工作流，避免与 WorkBuddy 内置桌面控制或其他客户端并发操作。
- `desktop_reset` 清空 Python 状态、释放持键并停止录制。服务重启也会丢失 Python 变量，需要重新观察窗口。

不设置这些环境变量时，原有客户端仍使用图像输出和 120 秒默认 Python 预算。无需更改 DeepSeek Harness 配置。

## 验收

在 WorkBuddy 中启用服务后，可先发出以下指令：

> 使用 windows-computer-use 的 desktop_windows 列出窗口，然后通过 desktop_run_code 获取 API 参考。暂时不要点击或输入。

继续验证：

1. 调用 `desktop_run_code` 执行 `answer = 41`，下一次执行 `inspect(answer + 1)`，应得到 42。
2. 执行 `from PIL import Image; inspect("合成图", Image.new("RGB", (32, 24), "red"))`。图像模式应得到图片块，纯文本模式应得到 `IMAGE_OMITTED` 提示。
3. 执行 `raise ValueError("compatibility probe")`，应返回 `isError: true`，随后仍可继续调用。
4. 执行 `while True: pass` 并传入 `timeout_s=0.1`，验证超时及后续恢复。
5. `desktop_reset()` 后执行 `inspect("answer" not in globals())`，应得到 True。

工具前缀由客户端决定，以实际发现列表为准。随后在专用测试应用中验证窗口发现、观察、中文输入及结果检查。协议连通不等于模型能理解截图并完成任务。

运行仓库测试：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

### 本分支验证记录（2026-12-08）

| 检查 | 结果 |
|---|---|
| MCP 2.3.0 + Pydantic 2.14.4 | 43/43 测试通过，无跳过 |
| MCP 1.16.0 + Pydantic 2.12.5 | 43/43 测试通过，无跳过 |
| WorkBuddy 安装包所带 TypeScript MCP SDK 1.29.0 | 两种图像模式 × 两种 Python SDK，4 组验证通过 |
| 配置生成与 Python 安装入口 | 本机两种配置已生成，editable 安装成功 |

客户端库探针直接加载本机 WorkBuddy 安装包内的 MCP SDK，在隔离的 `.venv/workbuddy-node` 中补齐其 Node 依赖。验证了 16 个工具发现、窗口列表、中文、合成图片、持久状态、标准错误、超时、取消和 reset；没有调用模型 API。日志位于本机忽略目录 `.venv/workbuddy-tests.log`、`.venv/workbuddy-mcp1-tests.log`、`.venv/workbuddy-sdk-probe.log`。

**尚未完成 WorkBuddy 应用界面和模型驱动的端到端验收**：没有修改用户现有 WorkBuddy 连接器配置；截图在聊天中的展示、模型图像理解及客户端停止按钮仍需按上述步骤验证。本机应用可执行文件版本为 5.5.2.0，不以客户端库探针替代整个产品的版本兼容承诺。

## 常见问题

- **无法移动鼠标或无法打开本机文件**：在 WorkBuddy 中运行本地桌面自动化任务时，如果出现鼠标无法移动、点击无响应或无法打开本机文件的情况，请在 WorkBuddy 设置/任务开关中**关闭沙箱（Sandbox）**即可恢复正常。

## 参考

- [WorkBuddy Connector 开发规范](https://open.workbuddy.cn/docs/connector)：stdio、JSON 字段及最低字段版本。
- [WorkBuddy 连接器使用说明](https://www.codebuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Connector)：添加与在任务中启用连接器。
- [WorkBuddy 更新日志](https://www.codebuddy.cn/docs/workbuddy/Changelog)：5.6.0 恢复自定义 MCP JSON 编辑。
