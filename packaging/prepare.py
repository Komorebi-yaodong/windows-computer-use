"""Generate the small application icon, UIA wrapper, and dependency notices."""
from importlib import metadata
from pathlib import Path
import sys
import comtypes.client
from win_cu.desktop_tray import icon_image

root = Path(__file__).resolve().parents[1]
(root / "build").mkdir(exist_ok=True)
icon_image().save(root / "build/desktop.ico", sizes=[(16,16), (24,24), (32,32), (48,48), (64,64)])
comtypes.client.GetModule("UIAutomationCore.dll")
notices = ["Windows Computer Use — bundled third-party software\n"]
python_license = Path(sys.base_prefix) / "LICENSE.txt"
if python_license.exists():
    notices.append("\nPython runtime\n" + python_license.read_text(encoding="utf-8") + "\n")
for dist in sorted(metadata.distributions(), key=lambda d: d.metadata.get("Name", "")):
    if dist.metadata.get("Name", "").lower() in ("pyinstaller", "pip", "setuptools", "altgraph", "pefile", "pyinstaller-hooks-contrib", "windows-computer-use"):
        continue
    notices.append(f"\n{'=' * 72}\n{dist.metadata['Name']} {dist.version}\n")
    for entry in dist.files or []:
        if any(part.lower().startswith(("license", "copying", "notice")) for part in entry.parts) and entry.suffix.lower() in ("", ".txt", ".md", ".rst"):
            try:
                notices.append(dist.locate_file(entry).read_text(encoding="utf-8") + "\n")
            except (OSError, UnicodeError):
                pass
(root / "build/desktop-notices.txt").write_text("".join(notices), encoding="utf-8")
