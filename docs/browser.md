# 在同一个 Chrome 或 Edge 里并行浏览

你继续使用当前页面，AI 在同一浏览器配置中新建后台标签页。网站可以沿用该配置的 Cookie 和本地存储。仅把登录信息保存在原标签页的站点可能需要重新登录。插件不复制 Cookie，也不占用 Windows 鼠标、键盘或剪贴板。

## 一次性设置

1. 在仓库根目录按 [README 方式 B](../README.zh-CN.md) 安装当前源码。使用固定的虚拟环境，浏览器以后会按绝对路径启动桥接程序。
2. 在 PowerShell 运行下面两条命令中对应浏览器的那一条。它会在当前用户的注册表中登记本机消息宿主，输出扩展目录。

   ```powershell
   .\.venv\Scripts\win-cu-desktop.exe --browser-install chrome
   .\.venv\Scripts\win-cu-desktop.exe --browser-install edge
   ```

3. 打开 `chrome://extensions` 或 `edge://extensions`，开启开发者模式，选择“加载已解压的扩展程序”，选中上一步输出的目录。源码安装的目录为 [src/win_cu/extension](../src/win_cu/extension)。扩展通过原生消息通信，申请 HTTP 和 HTTPS 网页的脚本权限。请先核对扩展来源和权限。
4. 在要使用的浏览器配置中点击扩展图标，看到 `ON` 即已连接。每个 Windows 登录会话一次只连接一个浏览器配置。切换前先点击图标断开旧连接。看到 `!` 时悬停查看原因。
5. 确认 MCP 客户端使用当前版本的服务并重新连接。旧的已发布安装包不含此功能。用当前代码重新构建的安装包可将上述命令里的程序替换为安装目录下的 `WinCuMcp.exe`。

## 在 desktop_run_code 中使用

以下代码只读取示例网页。你可以保持自己的标签页不动，检查前台页面是否保持原样。

```python
p = cua.browser.open("https://example.org/")
p.wait_text("Example Domain")
inspect(p.snapshot())
p.close()
```

同一会话可保留多个页面变量。先用 `snapshot()` 查看网页提供的名称，再对已授权的页面执行操作。以下示例假定页面有搜索框、查询按钮和结果区。

```python
p.fill("搜索", "中文关键词")
p.click("查询")
p.wait_text("查询结果", timeout_s=10)
inspect(p.get_text("css=#results", limit=2000))
p.scroll(600)
```

- `snapshot(limit=3000)` 返回标题、URL、最多 100 个控件和截断后的正文。`get_text()` 默认读取前 10000 个字符。只向模型返回任务所需的内容。
- `fill`、`click` 和 `get_text` 接受唯一控件名称，也可以用 `css=` 指定选择器。同名时停止。页面加载或目标尚未出现时默认等待最多 10 秒。
- `p.upload(target, paths)` 支持向 `<input type="file">`（包括常见的隐藏式上传控件）附加单个或多个本地文件（总计上限 50 MiB，自动分片通过原生消息传输，不弹出系统文件选择框、不抢前台焦点）。`click()` 仍会拦截 `input[type=file]` 以防误弹系统对话框。
- `goto(url)` 在同一标签页导航。跳转后用 `wait_text` 验证结果。超时或断开时先检查实际页面状态，避免重复提交。
- AI 新建的后台标签页会自动归入紫色的 **`WinCU`** 标签页分组，并在页面内显示细边框与顶部提示条。你可以随时切进去围观 AI 操作而不会中断任务；当你在页面中**点击/打字、按 `Esc`、点击“接管此页”、把标签页拖出 `WinCU` 分组或关闭标签页**时，旧页面变量立即永久失效。再次点击扩展图标可断开并释放所有页面。已经发出的请求无法撤回。`desktop_reset` 清除 Python 变量并保留网页，需要清理的页面请在重置前调用 `close()`。

## 使用边界

后台操作只支持普通 HTTP(S) 页面的主文档。普通跨标签链接在当前后台页打开。网页自身的脚本可能弹出新窗口或对话框。嵌入框架、密码输入、浏览器内部页面、要求真人输入的网站和冻结的后台标签页可能无法操作（本地文件上传请使用专门的 `p.upload(target, paths)` 接口）。遇到不支持的情况应停止并提示用户，后台接口不会自动切换到桌面输入。原有桌面录制和贝塞尔鼠标仍可单独使用。

本机桥接复用按登录会话隔离、经认证的 Windows 命名管道。扩展只接受自己创建的标签页句柄。只连接可信的 MCP 客户端，连接期间它们能以当前账号访问网站。网站内容属于外部输入，不能授权发送消息、付款或修改账号。后台页和前台页共享账号，退出登录或修改数据可能影响两边。

## 移除

先点击图标断开，在扩展管理页移除扩展。删除虚拟环境前运行 `.\.venv\Scripts\win-cu-desktop.exe --browser-remove chrome` 或将最后一项换成 `edge`。此命令仅移除对应浏览器的本机桥接登记。

## 开发验证

普通单元测试不需要浏览器。若要运行完整链路测试，在安装当前项目的 Windows 虚拟环境中安装支持 `connect_over_cdp(no_defaults=True)` 的 Playwright 和 Chromium，再执行以下命令。测试使用临时 Chromium 配置、本机网页和临时 Chromium 宿主登记，结束时清理。日常使用无需安装 Playwright。

```powershell
$env:WIN_CU_BROWSER_TEST = "1"
python -m unittest discover -s tests -p test_browser.py -v
```
