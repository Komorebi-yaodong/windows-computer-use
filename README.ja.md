# Windows Computer Use

<p align="center">
  <a href="README.md">English</a> |
  <a href="README.zh-CN.md">简体中文</a> |
  <strong>日本語</strong> |
  <a href="README.fr.md">Français</a> |
  <a href="README.de.md">Deutsch</a>
</p>

> **軽量・高精度・コンテキスト消費を抑えた Windows ネイティブデスクトップ自動化 MCP エンジン**  
> デフォルトはオーバーヘッドゼロの純粋な PC 操作。チュートリアル動画や操作マニュアルが必要なときだけ、擬人化カーソル録画・赤枠番号付きスクリーンショット・音声ナレーション・Word 手順書出力をオンデマンドで有効化できます。

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![CI](https://github.com/gongzhang9396-ui/windows-computer-use/actions/workflows/ci.yml/badge.svg)](https://github.com/gongzhang9396-ui/windows-computer-use/actions/workflows/ci.yml)
[![Platform Windows](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?logo=windows&logoColor=white)](src/win_cu)
[![MCP Ready](https://img.shields.io/badge/Protocol-MCP-10B981)](src/win_cu/mcp_server.py)
[![Tests](https://img.shields.io/badge/Tests-56%20Passed-22C55E)](tests/)
[![Release](https://img.shields.io/badge/Release-v0.6.0-6366F1)](https://github.com/gongzhang9396-ui/windows-computer-use/releases/tag/v0.6.0)
[![License MIT](https://img.shields.io/badge/License-MIT-F59E0B)](LICENSE)
[![Glama MCP Server](https://glama.ai/mcp/servers/gongzhang9396-ui/windows-computer-use/badges/score.svg)](https://glama.ai/mcp/servers/gongzhang9396-ui/windows-computer-use)

---

## 15 秒実測デモ（通常 UIA アプリ ＋ ゼロ UIA Unreal Engine 5.5）

**100% 実機自律操作＋リアルタイム `cua` コマンド HUD 録画** —— **46 ボックスのネイティブ UIA Set-of-Marks → 1 ターン REPL アプリ横断処理 → 1.4 ms OS モーダル自動処理 → ゼロ UIA の Unreal Engine 5.5 でのリアルタイム 3D 編集・ブループリントコンパイル・純 Pillow アイコン起動・相対マウス PIE プレイ**：

![15 秒フルデモ](https://github.com/gongzhang9396-ui/windows-computer-use/releases/download/v0.5.0/03_ultimate_fusion.webp)

| 1. 46 ボックス UIA Set-of-Marks ＆モーダル自動検知 | 2. ゼロ UIA Unreal Engine 5.5 リアルタイム 3D 編集 |
| :---: | :---: |
| ![ネイティブ 46 ボックス UIA Set-of-Marks](docs/assets/00_uia_som_46boxes.jpg) | ![UE 5.5 3D シーン](docs/assets/01_ue5_cf_transport_ship.jpg) |
| **3. 純 GUI ブループリント結線＆コンパイル** | **4. 純 Pillow アイコン再生 ＋ Win32 相対マウス PIE** |
| ![UE 5.5 ブループリント結線](docs/assets/02_ue5_blueprint_wired.jpg) | ![UE 5.5 PIE プレイ画面](docs/assets/03_ue5_pie_battle.jpg) |

> 個別デモ動画（中英音声付き MP4 / WebP）は [Release v0.5.0](https://github.com/gongzhang9396-ui/windows-computer-use/releases/tag/v0.5.0) · 実行サンプル 👉 [`examples/ue5-and-everyday-apps/`](examples/ue5-and-everyday-apps/)

---

## なぜこのエンジンなのか？主な技術的強み

従来の Computer Use 実装の多くは「1 クリックごとにフル解像度スクリーンショットを LLM に送り、ピクセル座標を推測する」方式のため、**Unreal Engine 5、Blender、CAD、Office、動画編集ソフト** のような重量級 Windows アプリでは、10 ステップほどでコンテキスト枯渇・高 DPI 座標ズレ・マルチバイト文字入力失敗・極端な遅延が起きます。

**`windows-computer-use` は Windows OS レイヤーから最適化しています：**

1. **セマンティック × ビジュアルのハイブリッド位置特定（盲目的な座標推測を排除）**
   - **Per-Monitor DPI Aware V2 ＋ ツールチップ座標ズレ防止 ＋ ステートレス座標空間（`v0.4.0`）**：125% / 150% スケーリングズレ、7px 影オフセット、ホバーツールチップによる意図しない座標シフトを根絶。明示的な `space="window"|"desktop"|"px"`、`click_px`/`drag_px`、および全 `TextMatch` への `screen_center` / `window_norm_center` を提供。
   - **キャッシュ高速化 ＋ 適応型ゼロ UIA スキップ（`UIAutomationCore.dll`）**：WPF / Electron の冗長ノードを枝刈りし、ポップアップやコンテキストメニューを捕捉。2 回連続で UIA=0 だった自前 GPU ウィンドウ（UE / Blender / Unity 等）はアプリ名をハードコードせず**自動学習でスキップ**（1 ステップ 100–300 ms 短縮）しつつ、OS 標準ダイアログは通常通り検出。
   - **ネイティブ WinRT OCR ＋ 高コントラスト拡大リトライ（`v0.4.0`）＋ OpenCV 不要のアイコン一致（`v0.5.0`）**：`desktop_find_text` / `desktop_click_text` / `desktop_wait_text` が **画像トークン消費ゼロ** で動作（未検出時は 2.5×–3.0× 拡大・2×2 タイル OCR で救出）。文字なしアイコンボタン（▶/■/`+` 等）も `cua.find_icon` / `cua.click_icon` / `cua.crop_template` により `cv2 → numpy → 純 Pillow` 自動フォールバックで ZNCC 検出（`400×100` ROI 約 28 ms、追加依存ゼロ）。
2. **DeepSeek スタイルの永続 Python 実行環境（`desktop_run_code`）＋ `v0.5.0` 高信頼・超高速プリミティブ**
   - `cua` オブジェクトを永続 REPL に常駐させ、ループ・条件分岐・画面安定待機・アプリ切替を **従来の 20 往復から 1 回のツール呼び出しに圧縮**。`inspect()` で必要なテキストや ROI 切り出し画像だけを選択的に返却し、コンテキスト爆発を防ぎます。
   - **厳格フォーカス検証・安全クローズ・ゼロ OCR モーダル検出（`v0.5.0`）**：`cua.focus(..., strict=True)` が実前景 `GetForegroundWindow() == hwnd` を検証（失敗時は `AttachThreadInput` で再試行し `covered_by_title` を報告）。`cua.close_window()` で安全に `WM_CLOSE` を送信し、`cua.handle_modal()` はポップアップ不在時に **約 1.4 ms（OCR 0 回・スクショ 0 回）** で即時返却。
   - **約 20 ms 超高速キャプチャ・局所領域待機・純 Win32 相対マウス（`v0.5.0`）**：`cua.observe(include_uia=False, include_ocr="never")` は 1920×1040 を **約 20.6 ms**（`.jpg` 保存込み約 30.1 ms）で取得。`cua.wait_region_change()` / `cua.wait_region_settle()` でタスクバーに干渉されない局所待機を実現し、`cua.mouse_move_rel(dx, dy)` の純 Win32 `MOUSEEVENTF_MOVE` で 3D ビューポートやゲーム・CAD・RDP の相対ポインタ操作に対応。
   - エラー時には押下中のキー・マウスボタンを自動で逆順解放。物理キルスイッチ（画面左上隅へ移動 / `Pause` / `Ctrl+Alt+Shift+Q`）でいつでも手動介入可能。
3. **完全な日本語・中国語・Unicode 入力**：`SendInput(KEYEVENTF_UNICODE)` とクリップボード退避付き貼り付けにより、長いファイルパスやマルチバイト引数も文字化けゼロで入力。
4. **明確なレイヤー分離：デフォルトは純粋操作、録画・出力は完全オプトイン**
   - 通常ツール（`desktop_click` / `desktop_type` / `desktop_run_code`）は **録画なし・音声なし・減速なし** のフルスピード実行。
   - 明示的に `desktop_demo(action="start", ...)` を呼び出した場合のみ、3 次ベジェ曲線の擬人化カーソル、StackShot 風赤枠番号付き PNG、ffmpeg `1920×1040@30fps` 録画、Word 手順書（`manual.docx`）、1 行 24 文字以内の ASS/SRT 字幕、任意の TTS ナレーションが有効化されます。各出力は個別のブールフラグ（`record_video`、`tts_voice`、`build_docx`、`mux_audio`、`burn_subtitles`）で自由に制御可能です。

---

## 操作スピード実測ベンチマーク

Windows 10/11（`1920×1040`）環境において、ネイティブ UIA アプリ（電卓・メモ帳・VS Code・Chrome）およびゼロ UIA の GPU エンジン（**Unreal Engine 5.5**・**Blender**）で実測した値：

| ステージ / 操作 | 純 GUI 実測時間 | 備考 |
|---|---:|---|
| 高速 `observe()`（`include_uia=False, include_ocr="never"`） | **約 20.6 ms**（メモリ）/ **約 30.1 ms**（`.jpg`） | 永続スレッドローカル `mss` ＋遅延エンコード（`1920×1040`） |
| ゼロ OCR モーダル検出 `handle_modal()`（待機 / 自動処理） | **約 1.4 ms**（不在）/ **約 285 ms**（閉鎖） | 純 Win32 モーダルプローブ（不在時は OCR 0 回・スクショ 0 回） |
| 純 Pillow アイコン一致（`400×100` ROI、`28×28` アイコン） | **約 28.0 ms** | OpenCV / NumPy 依存ゼロ；局所差分 `compute_frame_mad` **約 0.32 ms** |
| 単発 UIA 探索 / WinRT OCR テキスト特定 | **約 50 – 350 ms** | 局所 ROI 切り出し、全画面画像トークン不要 |
| 日常アプリ横断フロー（電卓計算 ＋ メモ帳入力 ＋ 保存ダイアログ処理） | **約 11 秒**（1 REPL 呼出） | 46 ボックス UIA SoM ＋ `strict=True` 切替 ＋ 無文字化け Unicode |
| ゼロ UIA UE 5.5 一括構築（14 アクター・約 100 数値項目） | **69 秒**（1 REPL フェーズ） | 暗色 Slate GPU 界面（`UIA = 0`）、ブループリント結線・PIE 検証込み |

---

## MCP ツール一覧（全 16 ツール）

- **ウィンドウ＆認識**：`desktop_windows`、`desktop_observe`（Set-of-Marks / 1:1 ROI ズーム / 0..1000 グリッド / フレーム差分重複排除）
- **画像ゼロのセマンティック操作**：`desktop_find_text`、`desktop_click_text`、`desktop_wait_text`
- **高精度入力＆制御**：`desktop_click`、`desktop_type`、`desktop_hotkey`、`desktop_drag`、`desktop_scroll`、`desktop_batch`、`desktop_wait`、`desktop_clipboard`
- **ステートフル長期オーケストレーション**：`desktop_run_code`、`desktop_reset`
- **オプトイン録画 / マニュアル出力（既定 OFF）**：`desktop_demo`（`start` / `step` / `narrate` / `stop` / `status`）

---

## クイックスタート

### 1. インストール（Windows 10/11 + Python 3.11+）

```powershell
git clone https://github.com/gongzhang9396-ui/windows-computer-use.git
cd windows-computer-use

python -m venv .venv
.\.venv\Scripts\Activate.ps1

# コアのデスクトップ操作エンジンのみ導入（通常利用におすすめ）
pip install -e .

# オプション：Word 手順書（.docx）出力を有効にする場合
pip install -e ".[demo]"
```

> 動画録画や音声合成出力を利用する場合は、`ffmpeg` を `PATH` に通しておいてください（例：`winget install Gyan.FFmpeg`）。

### 2. MCP サーバー登録

[`plugin/mcp_config.json`](plugin/mcp_config.json) を参考に、お使いの MCP クライアント（Antigravity / Claude Desktop / Cursor 等）へ登録します：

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

### 3. （任意）ローカル TTS 認証情報の設定（リポジトリには含めません）

`desktop_demo` モードで音声ナレーションやボイスクローンを利用する場合のみ設定します：

- 方法 A：環境変数 `MIMO_API_KEY` を設定
- 方法 B：`%USERPROFILE%\.win_cu_secrets.json` を作成：
  ```json
  {
    "mimo_api_key": "YOUR_API_KEY_HERE",
    "default_voice_ref": "C:\\path\\to\\your_reference_voice.wav"
  }
  ```

### 4. ユニットテストの実行

```powershell
python -m unittest discover -s tests -v
```

---

## ディレクトリ構成

```text
windows-computer-use/
├── src/win_cu/               # コアエンジン（Win32 DPI / UIA / WinRT OCR / 永続 REPL / 任意 Demo 録画）
├── plugin/                   # Antigravity / MCP プラグイン設定・ルール・Skill 定義
├── tests/                    # コアユニットテスト（23 件）
├── benchmarks/               # ネイティブ UIA Set-of-Marks OCR 検証画像
├── docs/assets/              # 実機デモスクリーンショット（UIA SoM + UE 5.5 + Blender）
├── examples/
│   └── ue5-and-everyday-apps/# 日常アプリ＆ゼロ UIA UE 5.5 純 GUI 実行サンプル
└── pyproject.toml
```

---

## セキュリティと適用範囲

- **権限昇格の禁止**：管理者権限（UAC / UIPI）ウィンドウに遭遇した場合は `ADMIN_UIPI_BLOCKED` を返却し、OS の保護境界を迂回しません。
- **シークレット完全除外**：API キー、認証情報、個人の音声データ、社内ホスト名はリポジトリに一切含まれません。
- **得意領域と境界**：業務系デスクトップソフトのフォーム・メニュー・ツール実行・アプリ間連携・3D エディタ操作に極めて強い一方、ピクセル単位のフリーハンド精密レタッチ用途には適しません。

---

## 謝辞・参考プロジェクト

AI・オープンソース技術に関する活発な議論と共有をいただいた **[LINUX DO](https://linux.do)** コミュニティ、ならびに本エンジンの設計・開発において参考にさせていただいた以下のオープンソースプロジェクトとエコシステムに感謝いたします：

- **[deepseek-ai/deepseek-harness (`cua-mcp`)](https://github.com/deepseek-ai/deepseek-harness)**：`desktop_run_code` の永続 Python REPL 実行、`inspect()` による選択的コンテキスト返却、およびエラー時の押下入力自動解放設計の着想元。
- **[orakulzero/agy-computer-use](https://github.com/orakulzero/agy-computer-use)** & **[CursorTouch/Windows-MCP](https://github.com/CursorTouch/Windows-MCP)**：Windows ネイティブ UIA ＋ Set-of-Marks 位置特定および軽量 MCP サーバー設計の参考。
- **[microsoft/UFO](https://github.com/microsoft/UFO)** & **[microsoft/OmniParser](https://github.com/microsoft/OmniParser)**：Windows GUI エージェント設計、UIA 枝刈り、および非 UIA キャンバス向け視覚グラウンディングの参考。
- **[rubenitx/stackshot](https://github.com/rubenitx/stackshot)**：オプトイン録画モードにおける赤枠＋ステップ番号付きチュートリアル画像注釈スタイルの着想元。
- **コア OSS エコシステム**：[Model Context Protocol (`mcp`)](https://github.com/modelcontextprotocol/python-sdk)、[`mss`](https://github.com/BoboTiG/python-mss)、[Pillow](https://github.com/python-pillow/Pillow)、[`comtypes`](https://github.com/enthought/comtypes)、[`pywinrt`](https://github.com/pywinrt/pywinrt)、[`python-docx`](https://github.com/python-openxml/python-docx)、[FFmpeg](https://ffmpeg.org/)。
