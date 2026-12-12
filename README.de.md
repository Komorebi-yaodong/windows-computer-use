# Windows Computer Use

<p align="center">
  <a href="README.md">English</a> |
  <a href="README.zh-CN.md">简体中文</a> |
  <a href="README.ja.md">日本語</a> |
  <a href="README.fr.md">Français</a> |
  <strong>Deutsch</strong>
</p>

> **Leichtgewichtige, präzise und kontextschonende MCP-Engine für native Windows-Desktop-Automatisierung.**  
> Standardmäßig reine Desktop-Steuerung ohne Overhead — und wenn Tutorials oder SOP-Handbücher gebraucht werden, lassen sich menschenähnliche Videoaufnahme, annotierte Screenshots, Sprachausgabe und Word-Export gezielt zuschalten.

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![CI](https://github.com/gongzhang9396-ui/windows-computer-use/actions/workflows/ci.yml/badge.svg)](https://github.com/gongzhang9396-ui/windows-computer-use/actions/workflows/ci.yml)
[![Platform Windows](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?logo=windows&logoColor=white)](src/win_cu)
[![MCP Ready](https://img.shields.io/badge/Protocol-MCP-10B981)](src/win_cu/mcp_server.py)
[![Tests](https://img.shields.io/badge/Tests-56%20Passed-22C55E)](tests/)
[![Release](https://img.shields.io/badge/Release-v0.6.0-6366F1)](https://github.com/gongzhang9396-ui/windows-computer-use/releases/tag/v0.6.0)
[![License MIT](https://img.shields.io/badge/License-MIT-F59E0B)](LICENSE)
[![Glama MCP Server](https://glama.ai/mcp/servers/gongzhang9396-ui/windows-computer-use/badges/score.svg)](https://glama.ai/mcp/servers/gongzhang9396-ui/windows-computer-use)

---

## 15-Sekunden-Live-Showcase (UIA-Alltags-Apps + Zero-UIA Unreal Engine 5.5)

100 % autonome Live-Ausführung mit Echtzeit-`cua`-HUD — **natives 46-Box-UIA-Set-of-Marks → 1-Turn-REPL über mehrere Apps → 1,4-ms-OS-Modalwächter → Zero-UIA Unreal Engine 5.5 Live-3D-Transform, Blueprint-Compile, reines Pillow-Icon-Play & relative Win32-Maus im PIE-Modus**:

![15s Voll-Showcase](https://github.com/gongzhang9396-ui/windows-computer-use/releases/download/v0.5.0/03_ultimate_fusion.webp)

| 1. Natives 46-Box-UIA Set-of-Marks & Modalwächter | 2. Zero-UIA Unreal Engine 5.5 Live-3D-Szene |
| :---: | :---: |
| ![46-Box UIA Set-of-Marks](docs/assets/00_uia_som_46boxes.jpg) | ![UE 5.5 3D-Szene](docs/assets/01_ue5_cf_transport_ship.jpg) |
| **3. Reines GUI-Blueprint-Wiring & Kompilierung** | **4. Pillow-Icon-Play + Win32 Relative Mouse PIE** |
| ![UE 5.5 Blueprint-Wiring](docs/assets/02_ue5_blueprint_wired.jpg) | ![UE 5.5 PIE-Gameplay](docs/assets/03_ue5_pie_battle.jpg) |

> Fokussierte Demos (vertonter CN/EN-MP4 + WebP) unter [Release v0.5.0](https://github.com/gongzhang9396-ui/windows-computer-use/releases/tag/v0.5.0) · Ausführbare Beispiele 👉 [`examples/ue5-and-everyday-apps/`](examples/ue5-and-everyday-apps/)

---

## Warum diese Engine? Zentrale Vorteile

Viele Computer-Use-Ansätze senden bei jedem Klick einen Vollbild-Screenshot an das LLM und schätzen rohe Pixelkoordinaten. Bei komplexen Windows-Desktop-Anwendungen (**Unreal Engine 5, Blender, CAD, Office, Videoschnitt**) sprengt das nach 10 Schritten das Kontextfenster, verrutscht bei 125 %/150 % DPI-Skalierung, verstümmelt Unicode-Eingaben und arbeitet träge.

**`windows-computer-use` löst diese Probleme direkt auf Windows-Systemebene:**

1. **Hybrides semantisches + visuelles Grounding (kein blindes Pixelraten)**
   - **Per-Monitor DPI Aware V2 + Tooltip-Schutz + zustandslose Koordinatenräume (`v0.4.0`)**: beseitigt 125 %/150 %-Skalierungsabweichungen, 7-px-Schattenversatz und Koordinatendrift durch Hover-Tooltips; bietet explizites `space="window"|"desktop"|"px"`, `click_px`/`drag_px` sowie `screen_center` & `window_norm_center` auf jedem `TextMatch`.
   - **Cache-beschleunigte & adaptive UI Automation (`UIAutomationCore.dll`)**: beschneidet WPF-/Electron-Knoten, erfasst Popups/Kontextmenüs und **überspringt GPU-Fenster mit 0 UIA-Elementen adaptiv** nach 2 Prüfungen (spart 100–300 ms/Schritt bei UE/Blender/Unity ohne hartkodierte App-Namen), während native Dateidialoge weiterhin erfasst werden.
   - **Natives WinRT-OCR + Kachel-Upscaling (`v0.4.0`) + Icon-Erkennung ohne OpenCV (`v0.5.0`)**: `desktop_find_text`, `desktop_click_text` und `desktop_wait_text` arbeiten lokal mit **null Bild-Tokens** (2,5×–3,0× kontrastreicher Zweitlauf bei Fehlschlag); für textlose Symbol-Buttons (▶/■/`+`) nutzen `cua.find_icon` / `cua.click_icon` / `cua.crop_template` ZNCC-Matching mit automatischem Fallback `cv2 → numpy → reines Pillow` (~28 ms auf 400×100 ROI ohne Zusatzabhängigkeiten).
2. **Persistente Python-Ausführung im DeepSeek-Stil (`desktop_run_code`) + `v0.5.0` Zuverlässigkeits- & Speed-Primitive**
   - Stellt das `cua`-Objekt in einer persistenten Python-REPL für Schleifen, Bedingungen, Status-Warten und App-Wechsel bereit — **reduziert 20 LLM-Roundtrips auf 1 Aufruf** und gibt über `inspect()` nur gezielte Texte oder ROI-Ausschnitte zurück.
   - **Strenge Fokusprüfung, sicheres Schließen & Zero-OCR-Modalwächter (`v0.5.0`)**: `cua.focus(..., strict=True)` prüft echtes `GetForegroundWindow() == hwnd` (inkl. `AttachThreadInput`-Retry und `covered_by_title`), `cua.close_window()` sendet sicheres `WM_CLOSE` mit `IsWindow`-Polling, und `cua.handle_modal()` erkennt Dialoge rein über Win32 in **~1,4 ms (0 OCR / 0 Screenshot ohne Dialog)**.
   - **~20-ms-Schnellerfassung, lokale Bereichs-Warteprimitive & relative Maus (`v0.5.0`)**: `cua.observe(include_uia=False, include_ocr="never")` erfasst 1920×1040 in **~20,6 ms** (~30,1 ms mit `.jpg`-Export); `cua.wait_region_change()` / `cua.wait_region_settle()` ersetzen blindes `sleep()` ohne Taskleisten-Störung; `cua.mouse_move_rel(dx, dy)` steuert 3D-Viewports, Spiele, CAD und RDP über reines Win32 `MOUSEEVENTF_MOVE`.
   - Löst bei Fehlern automatisch alle gedrückten Tasten und Maustasten in umgekehrter Reihenfolge und bietet einen physischen Kill-Switch (linke obere Bildschirmecke / `Pause` / `Ctrl+Alt+Shift+Q`).
3. **Zuverlässige Unicode- & Mehrsprachen-Eingabe**: `SendInput(KEYEVENTF_UNICODE)` sowie verlustfreies Einfügen mit Zwischenablage-Snapshot für lange Pfade, Umlaute und CJK-Zeichen.
4. **Klare Trennung: Standardmäßig reine Steuerung, Aufnahme strikt opt-in**
   - Reguläre Aufrufe (`desktop_click`, `desktop_type`, `desktop_run_code`) laufen in voller Geschwindigkeit mit **null Videoaufnahme, null TTS und null Verzögerung**.
   - Erst bei explizitem `desktop_demo(action="start", ...)` werden kubische Bézier-Mausbewegungen, nummerierte StackShot-PNGs, ffmpeg-Aufnahme (`1920×1040@30fps`), Word-SOP-Handbücher (`manual.docx`), einzeilige ASS/SRT-Untertitel und optionale TTS-Vertonung aktiviert — jedes Modul über einen eigenen Schalter (`record_video`, `tts_voice`, `build_docx`, `mux_audio`, `burn_subtitles`).

---

## Gemessene Ausführungsgeschwindigkeit (Praxis-Benchmark)

Live gemessen unter Windows 10/11 (`1920×1040`) über native UIA-Anwendungen (Rechner, Editor, VS Code, Chrome) sowie Zero-UIA-GPU-Engines (**Unreal Engine 5.5**, **Blender**):

| Phase / Aktion | Reine GUI-Zeit | Hinweis |
|---|---:|---|
| Schnelles `observe()` (`include_uia=False, include_ocr="never"`) | **~20,6 ms** (RAM) / **~30,1 ms** (`.jpg`) | Persistentes Thread-lokales `mss` + Lazy-Encode (`1920×1040`) |
| Zero-OCR-Modalwächter `handle_modal()` (Leerlauf / Schließen) | **~1,4 ms** (kein Dialog) / **~285 ms** (Klick) | Reine Win32-Prüfung (`0 OCR` / `0 Screenshot` ohne Modal) |
| Reines Pillow Icon-Matching (`400×100` ROI, `28×28` Icon) | **~28,0 ms** | Null OpenCV-/NumPy-Abhängigkeit; `compute_frame_mad` **~0,32 ms** |
| Einzelne UIA-Suche / WinRT-OCR-Lokalisierung | **~50 – 350 ms** | Lokaler ROI-Zuschnitt, keine Vollbild-Tokens |
| Alltags-Workflow über 2 Apps (Rechner + Editor + Speichern-Dialog) | **~11 s** (1 REPL-Aufruf) | 46 UIA-Boxen, strenger Fokuswechsel, verlustfreies Unicode |
| Zero-UIA UE 5.5 Batch-Bau (14 Actors, ~100 Zahlenfelder) | **69 s** (1 REPL-Phase) | Dunkle Slate-GPU-UI (`UIA = 0`), Blueprint-Compile & PIE-Test |

---

## MCP-Tool-Übersicht (16 Tools)

- **Fenster & Wahrnehmung**: `desktop_windows`, `desktop_observe` (Set-of-Marks / 1:1-ROI-Zoom / 0..1000-Raster / Frame-Diff-Deduplizierung)
- **Bildfreie Semantik-Ortung**: `desktop_find_text`, `desktop_click_text`, `desktop_wait_text`
- **Präzise Interaktion**: `desktop_click`, `desktop_type`, `desktop_hotkey`, `desktop_drag`, `desktop_scroll`, `desktop_batch`, `desktop_wait`, `desktop_clipboard`
- **Zustandsbehaftete Orchestrierung**: `desktop_run_code`, `desktop_reset`
- **Optionaler Demo-/SOP-Recorder (Standard AUS)**: `desktop_demo` (`start` / `step` / `narrate` / `stop` / `status`)

---

## Schnellstart

### 1. Installation (Windows 10/11 + Python 3.11+)

```powershell
git clone https://github.com/gongzhang9396-ui/windows-computer-use.git
cd windows-computer-use

python -m venv .venv
.\.venv\Scripts\Activate.ps1

# Kern-Engine für reine Desktop-Automatisierung (empfohlen für den Alltag)
pip install -e .

# Optional: Export von Word-SOP-Handbüchern (.docx)
pip install -e ".[demo]"
```

> Für optionale Videoaufnahme oder Audio-Muxing sollte `ffmpeg` im `PATH` verfügbar sein (z. B. `winget install Gyan.FFmpeg`).

### 2. Als MCP-Server einbinden

Siehe [`plugin/mcp_config.json`](plugin/mcp_config.json) zur Einbindung in deinen MCP-Client (Antigravity, Claude Desktop, Cursor usw.):

```json
{
  "mcpServers": {
    "windows-computer-use": {
      "command": "C:\\path\\to\\windows-computer-use\\.venv\\Scripts\\python.exe",
      "args": ["-m", "win_cu.mcp_server"],
      "env": {
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1"
      }
    }
  }
}
```

### 3. (Optional) Lokale TTS-Zugangsdaten (niemals ins Repo committen)

Nur erforderlich, wenn Sprachausgabe oder Voice-Cloning in `desktop_demo` genutzt werden soll:

- Option A: Umgebungsvariable `MIMO_API_KEY` setzen
- Option B: `%USERPROFILE%\.win_cu_secrets.json` anlegen:
  ```json
  {
    "mimo_api_key": "YOUR_API_KEY_HERE",
    "default_voice_ref": "C:\\path\\to\\your_reference_voice.wav"
  }
  ```

### 4. Unit-Tests ausführen

```powershell
python -m unittest discover -s tests -v
```

---

## Projektstruktur

```text
windows-computer-use/
├── src/win_cu/               # Kern-Engine (Win32 DPI / UIA / WinRT OCR / persistente REPL / optionaler Recorder)
├── plugin/                   # Antigravity-/MCP-Plugin-Manifest, Regeln und Skill-Definition
├── tests/                    # 23 zentrale Unit-Tests
├── benchmarks/               # UIA Set-of-Marks Referenzbild für OCR-Tests
├── docs/assets/              # Echte Showcase-Screenshots (UIA SoM + Unreal Engine 5.5 + Blender)
├── examples/
│   └── ue5-and-everyday-apps/# Ausführbare Pure-GUI-Beispiele (Alltags-Apps & Zero-UIA UE 5.5)
└── pyproject.toml
```

---

## Sicherheit & Einsatzgrenzen

- **Keine Rechteausweitung**: Fenster mit Administratorrechten (UAC / UIPI) melden sauber `ADMIN_UIPI_BLOCKED`; Windows-Sicherheitsgrenzen werden niemals umgangen.
- **Null Geheimnisse im Repository**: keine API-Keys, privaten Zugangsdaten, Sprachaufnahmen oder internen Hostnamen.
- **Stärken & Grenzen**: hervorragend geeignet für Desktop-Formulare, Menüs, Tool-Ketten, App-übergreifende Workflows, 3D-Editoren und Fang-gestützte Interaktionen; nicht für freie pixelgenaue Bildretusche gedacht.

---

## Danksagungen & Referenzen

Besonderer Dank gilt der Community **[LINUX DO](https://linux.do)** für wertvolle Diskussionen und Impulse rund um KI- und Open-Source-Werkzeuge sowie den folgenden Projekten und Ökosystemen, die wichtige Ideen zu dieser Engine beigetragen haben:

- **[deepseek-ai/deepseek-harness (`cua-mcp`)](https://github.com/deepseek-ai/deepseek-harness)** — Zentrale Inspiration für `desktop_run_code` (persistente Python-REPL-Steuerung, selektive Kontextprojektion via `inspect()` und automatisches Rückwärts-Lösen gehaltener Eingaben bei Fehlern).
- **[orakulzero/agy-computer-use](https://github.com/orakulzero/agy-computer-use)** & **[CursorTouch/Windows-MCP](https://github.com/CursorTouch/Windows-MCP)** — Inspiration für natives Windows-UIA- + Set-of-Marks-Grounding und leichtgewichtige MCP-Server-Anbindung.
- **[microsoft/UFO](https://github.com/microsoft/UFO)** & **[microsoft/OmniParser](https://github.com/microsoft/OmniParser)** — Impulse für Windows-GUI-Agentenarchitektur, UIA-Pruning und visuelles Grounding auf UIA-freien Flächen.
- **[rubenitx/stackshot](https://github.com/rubenitx/stackshot)** — Visuelle Inspiration für die rot umrahmten, durchnummerierten Schritt-Screenshots im optionalen Tutorial-Modus.
- **Open-Source-Basis-Stack**: [Model Context Protocol (`mcp`)](https://github.com/modelcontextprotocol/python-sdk), [`mss`](https://github.com/BoboTiG/python-mss), [Pillow](https://github.com/python-pillow/Pillow), [`comtypes`](https://github.com/enthought/comtypes), [`pywinrt`](https://github.com/pywinrt/pywinrt), [`python-docx`](https://github.com/python-openxml/python-docx) und [FFmpeg](https://ffmpeg.org/).
