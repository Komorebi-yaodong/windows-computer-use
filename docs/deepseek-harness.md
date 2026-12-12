# DeepSeek Harness 接入指南

本项目通过官方 `@deepseek-ai/dsh-mcp-client` 作为本地 stdio MCP 服务接入 Harness。保留 16 个 `desktop_*` 工具，不需要修改 Harness 源码。模型、API Key、会话历史和任务规划由 Harness 管理。

适用：Windows 10/11 交互式桌面、Python 3.11+、符合所选 Harness 版本要求的 Node.js，以及已配置模型的 DeepSeek Harness。服务必须运行在要操作的 Windows 登录会话中；本指南默认 Harness 也在原生 Windows 上运行。

## 安装并生成本机配置

在项目根目录用 PowerShell 执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m win_cu.dsh_config --output dsh.local.patch.yml
npx --yes @deepseek-ai/dsh web --patch ./dsh.local.patch.yml
```

也可以调用安装后提供的 `win-cu-dsh-config` 命令。配置生成器将当前 Python 的绝对路径和当前工作目录写入 UTF-8 YAML，正确转义中文、空格和 Windows 反斜杠。若从其他环境运行生成器，使用 `--python <已安装本项目的python.exe> --cwd <工作目录>`。生成器检查路径存在，不安装或验证另一个解释器中的依赖。

生成文件包含本机路径，`*.local.patch.yml` 已加入 `.gitignore`。默认不覆盖已有文件；主动重新生成时添加 `--force`。不提供 `--output` 时输出到 stdout。

可先检查 Harness 合成配置：

```powershell
npx --yes @deepseek-ai/dsh web --patch ./dsh.local.patch.yml --dump-config
```

生成的配置结构如下（路径仅作示例）：

```yaml
- insert:
    - id: windows_cu-mcp
      name: '@deepseek-ai/dsh-mcp-client'
      config:
        serverName: windows_cu
        transport: stdio
        command: 'C:/work/windows-computer-use/.venv/Scripts/python.exe'
        args: ['-m', 'win_cu.mcp_server']
        cwd: 'C:/work/windows-computer-use'
        env:
          PYTHONIOENCODING: 'utf-8'
          PYTHONUTF8: '1'
        startupTimeoutMs: 60000
        toolCallTimeoutMs: 660000
        toolLoading: eager
        failOnStartupError: true
```

这里的外层 `insert` 是 Harness patch 语法；不能直接使用其他客户端的 `mcpServers` JSON。`failOnStartupError` 使本 MCP 插件加载失败显式暴露，不保证整个 Harness 退出。客户端 660 秒预算高于 Python 工具最高 600 秒预算，但不是原生阻塞调用的强制终止保证。

Harness 处于快速迭代阶段。首次跑通后，应固定实际验证过的 `@deepseek-ai/dsh` 版本；不把未经验证的版本号写成兼容承诺。

本次已用 `@deepseek-ai/dsh@0.2.2-rc.5` 验证 patch 的 CLI 合成，该版本要求 Node.js >=24.9.0。配置合成不代表已经完成模型驱动的桌面任务。

## 工具和模型操作约定

默认命名空间是 `mcp__windows_cu__`。例如：

- `mcp__windows_cu__desktop_windows`
- `mcp__windows_cu__desktop_observe`
- `mcp__windows_cu__desktop_run_code`
- `mcp__windows_cu__desktop_reset`

MCP 服务的 instructions 会自动说明以下约定，无需另装 skill：

1. 首次调用 `desktop_run_code(get_api_reference=True)` 获取 API。本项目的 `cua` 是**同步 Python**，不是 Harness 内置的 JavaScript `cua` 对象；不要混用两套 API。
2. 先发现并确认目标窗口，再操作。优先 UIA 控件编号、OCR 文本；坐标操作明确指定 `space="window"` 或 `space="px"`。
3. 多步骤操作可用 `desktop_run_code` 编排；只将关键文字或截图传给 `inspect()`，操作后验证结果。
4. `desktop_run_code` 的 `timeout_s` 默认 120 秒，允许大于 0、最多 600 秒；长流程可拆成多个调用，变量在同一服务进程内保留。
5. 进程重启或 MCP 重连导致服务重启时，Python 变量丢失，需重新读取参考、发现窗口和观察界面。`desktop_reset` 清空变量、释放持键并停止录制。
6. 一台桌面只执行一个完整工作流。不要同时启动 Harness 内置 computer-use 和本服务去驱动同一桌面。

模型不支持图像时，使用 `desktop_observe(include_image=False, include_ocr="true")`、`desktop_find_text` 等文本工具。`inspect(cua.observe())` 会发送图像；复杂画布操作需要支持图像输入的模型路由及 Harness 附件能力。无需把 Base64 图片放进普通文本。

## 验收流程

不发送键鼠输入的初步验证：

1. `desktop_run_code(get_api_reference=True)` 能读取参考。
2. 执行 `probe = 41`，下一次执行 `inspect(probe + 1)`，应返回 42。
3. 执行 `from PIL import Image; inspect(Image.new("RGB", (32, 24), "red"))`，验证合成图片传递。
4. 执行 `raise ValueError("compatibility probe")`，结果应为 MCP `isError: true`。
5. `desktop_reset()` 后执行 `inspect("probe" not in globals())`，应返回 True。

然后在用户指定的测试应用中检查窗口发现、截图、中文输入和界面验证。协议测试不能替代模型能否理解截图及操作应用的验证。

运行仓库测试：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

`tests/test_dsh.py` 的 stdio 测试启动真实服务进程，用标准 JSON-RPC 完成握手、工具发现、变量持久化、Unicode、合成图片、失败、并发、取消和 reset。它不调用真实键鼠输入，不需要 DeepSeek 凭据。

### MCP SDK 版本

最低依赖已提高到 `mcp>=1.16.0`。MCP 1.6 在取消通知后会破坏活动会话，未纳入支持范围。1.x 和 2.x 分别使用 FastMCP 与 MCPServer 接口；1.x 另有 stdin EOF 转发，断开客户端时先取消活动请求，避免继续等待脚本或向关闭的会话写入结果。

若要复现 MCP 1.x 环境，使用仓库的约束文件，避免旧 SDK 与最新 Pydantic 内部接口不兼容：

```powershell
python -m venv .venv/mcp1
.\.venv\mcp1\Scripts\python.exe -m pip install -e ".[demo]" -c constraints/mcp1.txt
.\.venv\mcp1\Scripts\python.exe -m unittest discover -s tests -v
```

测试环境位于已忽略的 `.venv/mcp1` 内。详细版本与通过结果见改造计划的验证记录。

## 执行与隔离边界

- 所有 MCP 桌面工具在单一 worker 中串行执行，保留同一线程的 COM 和抓屏状态。取消后，原任务退出之前，新任务不能进入执行。
- MCP 取消通过协作信号传递；Python 脚本行和 GUI 输入检查点检测取消/超时。`time.sleep()`、COM 或其他原生阻塞调用需要先返回；这不是硬实时终止，也不能阻止脚本主动关闭 tracing 或捕获 `BaseException`。
- 普通退出时先取消/等待 worker，再释放持键、清理 REPL 和录制。强杀进程、系统崩溃或永不返回的原生调用不保证清理；此时需人工接管或重启服务。
- 多个 Harness 会话若共享同一 MCP 服务，会共享 Python 变量、窗口及观察状态。单次调用串行化不提供完整任务隔离，也不提供跨进程桌面锁。
- `desktop_run_code` 是正常 Python 执行环境，不是沙箱；应用白名单不限制任意 Python 对文件、网络和进程的访问。需要强隔离时在专用 Windows 虚拟机中运行。
- 失败的 Python 调用会保留已捕获的文字/stdout 和错误信息。为兼容 MCP 1.x，失败结果通过 `ToolError` 返回，失败前的图片不随错误发出；恢复后重新观察。

## 常见问题

| 现象 | 检查方式 |
|---|---|
| 没出现 `windows_cu` 工具 | 用 `--dump-config` 检查 insert；检查 command/cwd；在同一个 Python 中执行 `import win_cu` |
| 只有文字，没有模型可见截图 | 检查模型路由是否声明图像输入、附件功能是否启用；先用合成图排除桌面捕获问题 |
| 脚本报 `[TIMEOUT]` | 设置合理的 `timeout_s`，最长 600 秒，或拆成多个可验证步骤 |
| 客户端取消后短时间内新请求还在等待 | 旧调用可能尚未退出原生阻塞操作；为防交错输入，新请求会继续排队 |
| 取消以后变量仍在 | 取消不是事务回滚；已完成的桌面操作和变量修改保留。重新观察，必要时 reset |
| 桌面锁定、管理员窗口不可操作 | 检查交互式登录状态和 UIPI；不绕过 Windows 权限边界 |

## 官方参考

- [MCP 客户端配置与图片支持](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/mcp/mcp-client/README.md)
- [CLI patch 配置](https://github.com/deepseek-ai/deepseek-harness/blob/master/apps/cli/reference/README.md)
- [官方 insert 示例](https://github.com/deepseek-ai/deepseek-harness/blob/master/apps/cli/config/examples/mcp-memory/mcp-reference-memory.cordis.yml)
- [本次改造计划与验证记录](dsh-compatibility-plan.md)
