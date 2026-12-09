# AudioHub

OS 標準のオーディオ基盤（Windows: WASAPI / Linux: PipeWire・PulseAudio）を使い、
**出力デバイスの音量管理・出力セット（複数台同時出力）・EQ** を一か所で行うデスクトップアプリです。
ウィンドウを閉じてもトレイに常駐し、設定を維持します。

設計の詳細は `docs/audiohub_markdown.md`（企画書・詳細設計書）を参照してください。ファイル構成は [FileHub](https://github.com/GratifluxTools/FileHub) に合わせています。

## 対応環境

| OS | 音声基盤 | 出力の一覧・音量・ミュート | 既定の出力の切替 | 複数台同時出力 | EQ |
|---|---|---|---|---|---|
| Linux（PipeWire） | `pw-cli` を検出 | ○ | ○ | ○（module-combine-sink） | ○（設定ファイル書き出し） |
| Linux（PulseAudio） | `pactl` | ○ | ○ | ○ | 未対応 |
| Windows 10 / 11 | WASAPI（pycaw） | 既定の出力のみ | 未対応 | 未対応 | 未対応 |

Raspberry Pi（arm64）は Linux 版と同じ手順で動きます（ビルドは `AudioHub-linux-arm64`）。

## 主な機能

- **出力**：デバイス一覧、音量、ミュート、既定の出力への切替、カスタム名（例：「リビングスピーカー」）の付与
- **セット**：複数のデバイスと音量・ミュート・遅延補正の組み合わせを保存し、ワンクリックで切替
  - Bluetooth は **1セットにつき 1 台まで**（2台目を入れようとすると警告して保存しません）
  - 有線は台数制限なし
  - 複数台を選ぶと、結合シンク（`audiohub_set`）を作って同時出力します
- **EQ**：10 バンドのグラフィック EQ、標準プリセット（Flat / Bass Boost / Vocal / Movie / Gaming / Late Night）、ユーザー作成プリセット、プリアンプ（最大ブーストの分だけ自動で下げ、音割れを防ぎます）
- **トレイ常駐**：閉じるとトレイに残ります（設定で変更可）。トレイのメニューからセットを切り替えられます
- **多重起動の防止**：二つ目を起動すると、既存のウィンドウを前面に出します
- **バックアップ**：セット・プリセット・デバイス名を JSON で書き出し／読み込み
- **言語**：日本語 / English（再起動後に反映）
- **更新確認**：GitHub Releases の最新版を確認します（ダウンロードはブラウザで行います）

## 使い方（開発・実行）

```bash
pip install -r requirements.txt
python main.py
```

Linux で EQ を使う場合：EQ を適用すると `~/.config/pipewire/pipewire.conf.d/audiohub-eq.conf` が作られます。
`systemctl --user restart pipewire` で反映され、出力先に `audiohub_eq_input` を選ぶと EQ が効きます。

設定と索引（SQLite）の保存先は次のとおりです。

- Windows：`%APPDATA%\AudioHub`

Windows で既定の再生デバイスが無い場合（オーディオ機器の未接続・無効化）は、起動時に理由を画面下部に表示し、接続中のデバイス一覧だけを出します。
- Linux：`~/.config/audiohub`

環境変数 `AUDIOHUB_DATA_DIR` で場所を変えられます。

## アイコン

`assets/icon.png`（512px）と `assets/icon.ico` は `tools/make_icon.py` で生成します。
デザインを変えたい時はこのスクリプトを編集して `python tools/make_icon.py` を実行してください（PySide6 と Pillow が必要です）。

## テスト

```bash
python -m pytest tests -q
```

テストは GUI や実際の音声機器を使いません。DB・セットの検証・Bluetooth 制限・遅延補正・PipeWire 設定の生成・`pactl` 出力の解析を確認します。

## ビルド（GitHub Actions）

`.github/workflows/build.yml` が、Windows（x64）・Linux（x64）・Linux（arm64）のzipを作ります。

- 手動実行（workflow_dispatch）：成果物は Actions の Artifacts に入ります
- Release を公開：タグからバージョンを埋め込み、zip を Release に添付します

## 制限事項・未実装

- **Windows**：既定の出力の音量・ミュートのみ対応しています。既定デバイスの切替、複数台同時出力（ループバック転送）、システム全体の EQ（Equalizer APO 連携を含む）は未実装です。pycaw の挙動は実機での確認が必要です。
- **遅延補正**：セットに遅延値を保存し、補正量は計算できます（`routing.delay_compensation`）。ただし実際の遅延を音に適用する処理は未実装です。
- **バランス（L/R）**：保存項目はありますが、適用はしていません。
- **31 バンド EQ・パラメトリック EQ の画面**：データ構造は対応済みですが、画面からの編集は 10 バンドのみです。
- **入力（マイク）管理・ノイズ抑制・アプリ別ミキサー・グローバルホットキー・自動切替ルール**：未実装です（設計書の Phase 4）。

## 構成

```
AudioHub/
├── .github/workflows/build.yml   # テスト・ビルド・Release 添付
├── assets/                       # アイコン（icon.png / icon.ico）
├── tools/make_icon.py            # アイコン生成
├── audio_backend/                # OS別のオーディオ制御
│   ├── base.py                   # 共通インターフェース・MemoryBackend（テスト用）
│   ├── linux_pulse.py            # pactl（PulseAudio / PipeWire-pulse）
│   ├── linux_pipewire.py         # EQ を filter-chain として書き出す
│   └── windows_wasapi.py         # WASAPI（pycaw）
├── tests/                        # test_core.py / test_audio_mock.py
├── app_version.py
├── config.py                     # config.json と保存先
├── db.py                         # SQLite（デバイス・セット・EQ プリセット・バックアップ）
├── dsp_engine.py                 # EQ 計算・PipeWire 設定の生成
├── i18n.py                       # 日本語 / 英語
├── main.py                       # GUI（PySide6）
├── presets.py                    # 標準 EQ プリセット
├── routing.py                    # セットの検証・適用（BT 1台制限・音量・遅延補正）
├── single_instance.py            # 多重起動の防止（QLocalServer）
├── tray.py                       # システムトレイ
├── updater.py                    # 最新版の確認
├── pyproject.toml
└── requirements.txt
```

## ライセンス

未設定です。公開前に LICENSE を追加してください。
