# Build two launchers sharing one runtime directory; no one-file extraction at startup.
from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules, collect_data_files, copy_metadata

root = Path(SPECPATH).parent
hidden = collect_submodules("winrt") + collect_submodules("comtypes.gen")
hidden += ["pystray._win32", "PIL.ImageDraw", "PIL.ImageFont", "win_cu.desktop_tray"]
datas = collect_data_files("winrt") + copy_metadata("mcp") + copy_metadata("mcp-types")
datas += [(str(root / "LICENSE"), "."), (str(root / "docs/desktop-install.md"), ".")]
datas += [(str(root / "build/desktop-notices.txt"), ".")]
datas += [(str(root / "src/win_cu/extension"), "win_cu/extension")]
a = Analysis([str(root / "packaging/desktop_entry.py")], pathex=[str(root / "src")],
             binaries=[], datas=datas, hiddenimports=hidden,
             excludes=["pytest", "numpy", "pandas", "matplotlib", "IPython", "docx", "lxml", "cv2"],
             noarchive=False, module_collection_mode={"pystray": "py"})
pyz = PYZ(a.pure)
common = dict(exclude_binaries=True, debug=False, strip=False, upx=False,
              icon=str(root / "build/desktop.ico"), version=str(root / "packaging/version.txt"))
tray = EXE(pyz, a.scripts, [], name="WindowsComputerUse", console=False, **common)
bridge = EXE(pyz, a.scripts, [], name="WinCuMcp", console=True, **common)
app = COLLECT(tray, bridge, a.binaries, a.datas, strip=False, upx=False, name="WindowsComputerUse")
