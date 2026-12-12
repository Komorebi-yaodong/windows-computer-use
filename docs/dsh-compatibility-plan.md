# DeepSeek Harness 兼容性改造计划

日期：2026-12-08  
目标分支：`dsh`  
接入方式：DeepSeek Harness 官方 `@deepseek-ai/dsh-mcp-client` → stdio → 本项目 Python MCP 服务。

## 目标与范围

保留现有 16 个 `desktop_*` 工具及 Windows UIA/OCR/键鼠引擎，让 Harness 能发现工具、调用持久 Python 会话、接收截图并正确识别失败。模型、凭据和任务规划继续由 Harness 管理。

本次交付通用 MCP 集成，不新增 Cordis provider、不替换 Harness 自带的 `cua` API，也不增加远程 HTTP 服务。单个服务进程仍对应一个持久桌面会话；同一桌面只运行一个操作流程。

## 实施步骤

- [x] 核对现有代码、工作区状态和官方 Harness MCP 配置。
- [x] 先保存本计划，再创建 `dsh` 分支。
- [x] 创建并切换至 `dsh` 分支。
- [x] 增加可生成本机绝对 Python 路径、工作目录的 Harness patch 配置入口，避免依赖客户端 PATH。
- [x] 增加接入说明、模型操作约定、纯文本/图像模式和验收示例。
- [x] 将工具执行错误映射为 MCP `isError`，保留原始错误信息及失败前文字输出。
- [x] 串行化服务内的桌面工具执行，避免共享窗口状态、REPL 和 stdout 捕获相互干扰。
- [x] 加强 Python 执行的有界等待/取消处理及服务关闭时的持键释放；明确原生阻塞调用和强制终止的限制。
- [x] 增加真实 stdio 协议测试：握手、16 个工具、持久变量、reset、错误、Unicode、合成图片及取消/超时。
- [x] 运行原有测试、新增测试及配置校验，记录环境、结果和未完成的外部验证。
- [x] 更新中英文 README 的 Harness 接入入口。

## 实现原则

1. 兼容现有 MCP 客户端，保留工具名和原有参数；新增参数提供默认值。
2. stdout 专用于 MCP 通信；Python 脚本输出进入工具结果，日志走 stderr。
3. Harness 连接超时应大于服务端 Python 执行预算；取消后不能允许旧任务继续与新任务交错操作。
4. 图片沿用 MCP `ImageContent`，不塞进普通文本；模型需要图像输入能力和 Harness 附件支持。
5. 普通 Python 运行环境不宣称沙箱隔离；进程白名单不限制任意 Python 的系统访问。
6. 不使用真实鼠标/键盘操作作为自动化测试；界面驱动使用 mock，图片使用合成图。

## 验收标准

- 生成的 patch 使用 `insert`、`serverName`、`transport: stdio` 和明确的 UTF-8 环境。
- 客户端发现且仅发现现有 16 个工具；服务 instructions 说明这是 Python API。
- 两次调用之间变量保留，reset 后变量清除。
- Python 异常及引擎异常具有 `isError: true`，成功结果正常返回。
- 文字与图片内容块顺序、MIME 类型和 Unicode 内容正确。
- 并发请求不同时访问共享引擎；超时/取消能够中止可协作的 Python 执行，服务随后仍可调用。
- 原有测试不回归；需要外部资源的跳过项如实记录。
- 无凭据时不伪称已完成 DeepSeek 模型实机操作；本地协议验证与 Harness/模型端验证分别列出。

## 后续可选阶段

- 正式 Cordis provider 包装与生命周期注册。
- 每会话独立 worker、跨进程桌面锁和资源额度。
- 对无法协作取消的原生调用提供进程级终止和恢复。

## 参考

- [Harness MCP client](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/mcp/mcp-client/README.md)
- [官方 insert patch 示例](https://github.com/deepseek-ai/deepseek-harness/blob/master/apps/cli/config/examples/mcp-memory/mcp-reference-memory.cordis.yml)
- [Harness CLI](https://github.com/deepseek-ai/deepseek-harness/blob/master/apps/cli/reference/README.md)

## 验证记录

### 已完成

- 原有 23 项测试在改造前全部通过。
- 新增 9 项测试覆盖配置、worker 串行化、排队取消、超时恢复、真实 stdio、活动任务 EOF 关闭等。
- `dsh.local.patch.yml` 已生成在项目根目录，含本机 `.venv/Scripts/python.exe` 绝对路径；该文件被 Git 忽略。
- 使用隔离的 `DSH_HOME=.venv/dsh-validation-home` 运行 `npx --yes @deepseek-ai/dsh@0.2.2-rc.5 web --patch ./dsh.local.patch.yml --dump-config`，退出码 0，合成配置包含正确的 `windows_cu-mcp` 条目。
- Node.js：26.13.1；Python：3.12.12；Windows 原生环境。

### 兼容性决策

- MCP 1.6 配合最新 Pydantic 首先出现内部符号导入错误；使用旧版 Pydantic 后，其取消通知仍会破坏会话。因此最低依赖由 1.6 提升至 1.16，不通过绕开取消测试来宣称支持。
- MCP 1.16 的 EOF 行为会等待活动任务。增加输入流 EOF 取消转发，防止客户端断开后脚本继续运行、或返回结果写入已关闭会话。
- `constraints/mcp1.txt` 固定 MCP 1.16.0、Pydantic 2.12.5、pydantic-settings 2.12.0，用于复现旧 SDK 验证。
- 为兼容 SDK 1.x，工具异常通过 `ToolError` 映射为 `isError`；错误时保留文字输出，失败前图像需要恢复后重新观察。

### 最终测试矩阵

| 环境/检查 | 结果 |
|---|---|
| MCP 2.3.0 + Pydantic 2.14.4，完整 unittest | 32/32 通过，4.406 秒，无跳过 |
| MCP 1.16.0 + Pydantic 2.12.5，完整 unittest | 32/32 通过，4.214 秒，无跳过 |
| DSH 0.2.2-rc.5 配置合成 | 退出码 0，MCP 条目及路径正确 |
| `python -m compileall -q src tests` | 通过 |
| `git diff --check` | 通过 |

测试日志保存在本机已忽略的 `.venv/all-tests.log`、`.venv/mcp1-tests.log` 和 `.venv/dsh-config-check.log`。

### 尚未进行的外部验证

未使用 DeepSeek API 凭据运行真实模型驱动的桌面任务；尚未验证 Harness UI 中截图的显示及具体模型的图像理解。这不影响本地 MCP 协议及配置合成验证，但不应标记为模型端到端验收完成。
