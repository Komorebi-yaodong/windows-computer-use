"""Windows tray lifecycle and explicit multi-client configuration UI."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import threading

from PIL import Image, ImageDraw


def icon_image():
    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((4, 8, 60, 49), radius=8, fill="#2563eb")
    draw.rounded_rectangle((10, 14, 54, 41), radius=3, fill="#eff6ff")
    draw.polygon([(25, 21), (25, 37), (30, 32), (35, 39), (39, 37), (34, 30), (41, 29)], fill="#2563eb")
    draw.rectangle((27, 49, 37, 56), fill="#2563eb")
    draw.rounded_rectangle((19, 55, 45, 60), radius=2, fill="#2563eb")
    return image


def run_tray(host):
    import pystray
    from .desktop_host import control

    def background(action):
        def invoke(icon, item):
            def run():
                try:
                    control(host.directory, action)
                finally:
                    icon.update_menu()
            threading.Thread(target=run, daemon=True).start()
        return invoke

    def configure(icon, item):
        command = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, "-m", "win_cu.desktop_app"]
        subprocess.Popen(command + ["--configure", "--data-dir", str(host.directory)], creationflags=subprocess.CREATE_NO_WINDOW)

    def status(item):
        state = host.status()
        return ("运行中" if state["running"] else "已停止") + " · 控制方：" + (state["owner"] or "空闲")

    icon = pystray.Icon("WindowsComputerUse", icon_image(), "Windows Computer Use",
        menu=pystray.Menu(
            pystray.MenuItem(status, None, enabled=False),
            pystray.MenuItem("启动服务", background("start"), enabled=lambda item: not host.running),
            pystray.MenuItem("停止服务", background("stop"), enabled=lambda item: host.running),
            pystray.MenuItem("释放当前控制权（重置该连接）", background("release")),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("客户端接入设置…", configure, default=True),
            pystray.MenuItem("打开导出配置", lambda icon, item: os.startfile(str(host.directory / "configs"))),
            pystray.MenuItem("打开日志", lambda icon, item: os.startfile(str(host.directory / "logs"))),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出", background("shutdown")),
        ))

    def setup(icon):
        icon.visible = True
        (host.directory / "configs").mkdir(exist_ok=True)
        while not host.exiting.wait(1):
            icon.title = "Windows Computer Use · " + status(None)
            icon.update_menu()
        icon.stop()
    icon.run(setup)


def configure_window(directory: Path):
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    from .desktop_config import apply_selections, client_paths, read_json
    from .desktop_host import CLIENTS

    root = tk.Tk()
    root.title("Windows Computer Use · 客户端接入")
    root.geometry("820x380")
    root.minsize(700, 380)
    frame = ttk.Frame(root, padding=20)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="选择要接入的客户端，可多选", font=("Microsoft YaHei UI", 13, "bold")).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 12))
    saved = read_json(directory / "integrations.json")
    records = saved.get("clients", {})
    targets = client_paths()
    enabled, paths = {}, {}
    labels = {"antigravity": "Antigravity（反重力）", "workbuddy": "WorkBuddy", "dsh": "DeepSeek Harness"}
    for index, client in enumerate(CLIENTS, 1):
        enabled[client] = tk.BooleanVar(value=client in records)
        paths[client] = tk.StringVar(value=records.get(client, {}).get("path", str(targets[client])))
        ttk.Checkbutton(frame, text=labels[client], variable=enabled[client]).grid(row=index, column=0, sticky="w", pady=8)
        ttk.Entry(frame, textvariable=paths[client], width=65).grid(row=index, column=1, sticky="ew", padx=8)
        def browse(c=client):
            result = filedialog.asksaveasfilename(title="选择客户端实际使用的配置文件", initialfile=Path(paths[c].get()).name,
                                                initialdir=str(Path(paths[c].get()).parent), confirmoverwrite=False)
            if result:
                paths[c].set(result)
        ttk.Button(frame, text="选择…", command=browse).grid(row=index, column=2)
    text_only = tk.BooleanVar(value=saved.get("image_mode") == "text")
    ttk.Checkbutton(frame, text="纯文本模式（模型不支持图片时启用）", variable=text_only).grid(row=4, column=0, columnspan=3, sticky="w", pady=12)
    ttk.Label(frame, text="保存前自动备份。保留其他服务；取消勾选会移除本程序管理的接入配置。\n配置位置随客户端版本而异，可手动选择。保存后在客户端刷新 MCP。\n同一时刻只允许一个连接控制桌面；任务结束调用 desktop_reset 释放控制权。", wraplength=760).grid(row=5, column=0, columnspan=3, sticky="w", pady=8)
    def save():
        try:
            apply_selections(directory, [c for c in CLIENTS if enabled[c].get()], {c: paths[c].get() for c in CLIENTS},
                             "text" if text_only.get() else "inline")
        except Exception as exc:
            messagebox.showerror("未修改客户端配置", str(exc) + "\n可从导出配置目录进行手动接入。")
            return
        messagebox.showinfo("配置已保存", "请在选中的客户端刷新 MCP 或重新启动客户端。\n使用时请保持本程序的托盘服务运行。")
    ttk.Button(frame, text="保存接入设置", command=save).grid(row=6, column=1, sticky="e", pady=12)
    frame.columnconfigure(1, weight=1)
    root.mainloop()
