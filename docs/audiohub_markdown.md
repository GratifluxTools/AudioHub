# AudioHub 詳細設計書・企画案

## 1. プロジェクト概要

### 1.1 コンセプト
**AudioHub** は、Windows および Linux（Raspberry Pi を含む）環境において、OS 標準のオーディオ基盤を活用しながら、高度な音声出力・入力管理、マルチデバイス同時出力、イコライザー（EQ）や DSP 処理を一元管理できるクロスプラットフォーム・デスクトップアプリケーションです。

- **対応スコープ**: シングルデバイス（ローカルPC / Raspberry Pi 単体完結型）
- **アーキテクチャ方針**: [GratifluxTools/FileHub](https://github.com/GratifluxTools/FileHub) の構成（Python ベース、SQLite、多言語対応、多重起動防止、自動更新チェック、GitHub Actions による自動ビルド）を踏襲。
- **永続性**: アプリのメインウィンドウを閉じても、音量・EQ・マルチ出力設定が維持される設計。

---

## 2. 動作環境・OS標準オーディオ基盤の活用

| OS / 環境 | 利用する標準オーディオ基盤 | 永続化・高度な機能の実現アプローチ |
| :--- | :--- | :--- |
| **Linux (Desktop / Raspberry Pi OS)** | **PipeWire / WirePlumber**（推奨・最新標準）<br>または **PulseAudio**（レガシー互換） | - `wpctl` / `pw-cli` / `pactl` および Python バインディングを活用<br>- マルチ出力：`module-combine-sink` または PipeWire の仮想シンク＋リンク機能<br>- EQ / DSP：PipeWire の `filter-chain`（LADSPA / LV2 / 組み込みフィルタ）を設定ファイル（`~/.config/pipewire/pipewire.conf.d/`）へ書き出し、**アプリ終了後もOS側で完全適用** |
| **Windows (10 / 11)** | **Windows Core Audio API (WASAPI)**<br>（`pycaw` / `comtypes` 等を利用） | - OS標準のデバイス一覧・音量・デフォルトデバイス・アプリ別ミキサーを制御<br>- **重要設計（Windowsの仕様対応）**: Windows標準機能単体では「マルチ出力」や「システム全体EQ」をアプリ完全終了後に維持できないため、**軽量なバックグラウンド常駐（システムトレイ / Windowsサービス）** による WASAPI ループバック転送＆DSP処理（または Equalizer APO 等の標準APOフック連携オプション）で「ウィンドウを閉じても適用され続ける」体験を実現 |

---

## 3. 主要機能一覧

### 3.1 出力管理・高度な音声設定（Output & DSP）
1. **基本制御**
   - マスター音量、デバイス別音量、ミュート、左右バランス（L/R パン）
   - 出力デバイスのサンプルレート・ビット深度の確認および切替（対応環境のみ）
2. **イコライザー（EQ）＆ DSP エフェクト**
   - **グラフィック EQ**（10バンド / 31バンド）および **パラメトリック EQ**（周波数・ゲイン・Q値を自由設定）
   - **プリアンプ / ゲイン調整**（クリッピング防止リミッター付き）
   - **ダイナミクス処理**: コンプレッサー、リミッター、ラウドネス補正（小音量時の低音・高音補正）
   - **音場・特殊処理**: バスブースト、ステレオワイドナー、モノラルダウンミックス、クロスフィード（ヘッドホン向け）
   - **プリセット管理**: Flat, Bass Boost, Vocal, Movie, Gaming, Late Night などの標準プリセット＋ユーザーカスタム保存
3. **アプリ終了後の設定維持**
   - **閉じるボタンの挙動**: 設定により「システムトレイへ最小化して常駐」または「OSオーディオサーバーへ設定を書き出して終了（Linux PipeWire）」を選択可能
   - **OS起動時の自動適用**: スタートアップ登録により、PC / Raspberry Pi 起動時に前回のセット・EQ・音量を自動復元

### 3.2 マルチデバイス同時出力＆「セット」機能
1. **デバイス識別・カスタマイズ**
   - 接続されているオーディオデバイス（USB DAC、3.5mmジャック、HDMI、Bluetooth 等）を自動検出
   - 各デバイスに **カスタム名（エイリアス）**（例：「リビングスピーカー」「作業用ヘッドホン」「寝室BT」）や **アイコン・メモ** を付与し、ハードウェアIDと紐付けてデータベースに保存
2. **同時出力ルール**
   - **有線デバイス**: 台数制限なし（システムリソースの許す限り何台でも同時出力可能）
   - **Bluetooth デバイス**: 帯域・プロファイル（A2DP）および遅延の制約を考慮し、**原則 1セットにつき 1台まで** に制限（UI上で2台目を選ぼうとした際に警告・自動排他制御を行う）
3. **出力セット（プロファイル）の作成・保存・切替**
   - 複数のデバイスを組み合わせた「セット」を無制限に作成・保存可能（例：「映画鑑賞セット：HDMI + 有線サブウーファー」「作業セット：有線スピーカー + BTイヤホン」）
   - ワンクリックまたはホットキーで瞬時にセットを切り替え
4. **セット内の個別制御**
   - **個別音量調整・個別ミュート**: セット内の各デバイスごとに独立した音量スライダーを配置（マスター音量と連動する比率維持モード / 独立モード切替）
   - **個別遅延補正（オフセット調整）**: Bluetooth と有線スピーカーを同時出力した際の音ズレ（レイテンシ差）をミリ秒（ms）単位で手動・半自動補正する機能

### 3.3 入力管理機能（Input & Mic DSP）
1. **基本制御**
   - マイク・ライン入力デバイスの選択、カスタム名付与、入力ゲイン調整、ミュート
   - 入力レベルのリアルタイム監視（クリッピング警告表示）
2. **入力用 DSP エフェクト**
   - **ノイズ抑制**: 背景ノイズ低減（PipeWire RNNoise モジュールや軽量フィルタ活用）
   - **ノイズゲート**: 一定音量以下の環境音・キーボード打鍵音をカット
   - **コンプレッサー / リミッター**: 声の大小を均一化し、音割れを防止
   - **入力 EQ / ローカットフィルタ**: 空調の低周波ノイズ除去や声質の明瞭化
3. **高度な入力機能**
   - **マイクモニタリング（サイドトーン）**: 自分のマイク入力を指定した出力デバイス（またはセット）へ低遅延で返却
   - **仮想マイク・マルチ入力ミックス**: 複数のマイクやBGMをミックスして1つの仮想入力として通話・配信アプリへ渡す機能（特に Linux PipeWire で強力に動作）
   - **入力セット（プロファイル）**: 「Web会議用」「配信用」「楽器録音用」など、デバイスとDSP設定の組み合わせを保存・切替

### 3.4 その他・利便性を高める追加機能
- **アプリ別音量ミキサー＆ルーティング**: 起動中のアプリごとに音量調整や、個別の出力デバイス/セットへの割り当て（例：ブラウザはスピーカー、通話はヘッドホン）
- **リアルタイム・ビジュアライザー**: 出力/入力のピークレベルメーター、簡易スペクトラムアナライザ
- **自動切替ルール（オートメーション）**: 「特定のUSBヘッドホンを接続したら自動で『作業セット』に切り替える」などのトリガー設定
- **グローバルホットキー**: アプリが裏にあっても、ショートカットキーでセット切替・マイクミュート・音量調整が可能
- **システムトレイ常駐＆クイックメニュー**: トレイアイコンの右クリックからセット切替、音量変更、EQオン/オフを即座に実行
- **設定のバックアップ＆復元**: すべてのセット・デバイス名・EQプリセットを JSON 形式でエクスポート／インポート
- **多言語対応（i18n）**: 日本語・英語の切り替え（`i18n.py`）
- **テーマ切替**: ライトモード / ダークモード / OS連動

---

## 4. プロジェクト構成（FileHub 準拠）

`GratifluxTools/FileHub` のモジュール分割と開発体験を踏襲したディレクトリ構成です。

```text
AudioHub/
├── .github/
│   └── workflows/
│       └── build.yml           # Windows / Linux (x64, ARM64) 自動テスト・ビルド・リリース
├── assets/
│   ├── icon.png                # アプリアイコン
│   └── tray_icons/             # トレイ用アイコン（通常・ミュート時など）
├── audio_backend/              # OS別オーディオ制御抽象化レイヤー
│   ├── __init__.py
│   ├── base.py                 # 共通インターフェース定義
│   ├── linux_pipewire.py       # Linux PipeWire / WirePlumber 実装
│   ├── linux_pulse.py          # Linux PulseAudio フォールバック実装
│   └── windows_wasapi.py       # Windows WASAPI + バックグラウンドルーティング実装
├── tests/
│   ├── test_core.py            # DB・設定・セット管理・バリデーションの単体テスト
│   └── test_audio_mock.py      # モックバックエンドを用いたルーティング・BT制限テスト
├── .gitignore
├── LICENSE
├── README.md
├── app_version.py              # アプリバージョン管理（例: APP_VERSION = "0.1.0"）
├── config.py                   # ユーザー設定の読み書き（JSON/SQLite連携）
├── db.py                       # SQLite データベース管理（デバイス別名、セット、EQプリセット等）
├── dsp_engine.py               # EQ・フィルタ計算、PipeWire設定生成、DSPパラメータ管理
├── edition.py                  # エディション・ビルド種別管理（Desktop / RPi 等）
├── hotkeys.py                  # グローバルショートカット管理
├── i18n.py                     # 多言語翻訳辞書（日本語 / 英語）
├── main.py                     # GUI エントリーポイント（PySide6 / PyQt6 または CustomTkinter）
├── paths.py                    # OS別設定ディレクトリ・ログ・DBパス解決
├── presets.py                  # 標準EQ・入力DSPプリセット定義
├── pyproject.toml              # プロジェクトメタデータ・Linter/Test設定
├── requirements.txt            # 依存パッケージ一覧
├── routing.py                  # マルチデバイス出力セット・BT1台制限・遅延補正ロジック
├── single_instance.py          # 多重起動防止（ロックファイル / ローカルソケット）
├── tray.py                     # システムトレイ常駐・クイックメニュー制御
└── updater.py                  # GitHub Releases を用いた最新バージョン確認
```

---

## 5. データベース設計概要 (`db.py` / SQLite)

| テーブル名 | 主なカラム | 役割 |
| :--- | :--- | :--- |
| `devices` | `device_id` (PK), `os_name`, `custom_name`, `device_type` (output/input), `connection_type` (wired/bluetooth/virtual), `icon`, `last_seen` | デバイスの識別名・接続種別の永続保存 |
| `output_sets` | `set_id` (PK), `name`, `description`, `master_volume`, `eq_preset_id`, `is_active` | 出力セット（プロファイル）の定義 |
| `output_set_members` | `id` (PK), `set_id` (FK), `device_id` (FK), `volume`, `is_muted`, `delay_ms`, `balance` | セットに含まれる各デバイスと個別音量・遅延設定 |
| `input_sets` | `set_id` (PK), `name`, `device_id`, `gain`, `noise_suppression`, `noise_gate_db`, `eq_preset_id`, `monitor_target_id` | 入力セットと入力DSP設定の保存 |
| `eq_presets` | `preset_id` (PK), `name`, `target_type` (output/input), `bands_json`, `preamp_db`, `is_builtin` | EQおよびDSPプリセットの保存 |
| `automation_rules` | `rule_id` (PK), `trigger_device_id`, `event_type` (connect/disconnect), `target_set_id`, `enabled` | デバイス接続時の自動切替ルール |

---

## 6. 技術スタック案

- **言語**: Python 3.11+
- **GUI フレームワーク**: **PySide6**（推奨：システムトレイ、ダークモード、カスタムスライダー、リアルタイムレベルメーター描画に強く、Windows/Linux/Raspberry Pi のいずれでも安定動作）
- **オーディオ制御**:
  - Linux: `pulsectl` / `subprocess` (`pw-cli`, `wpctl`, `pactl`) / PipeWire 設定ファイル生成
  - Windows: `pycaw`, `comtypes`, `sounddevice` / `numpy`（マルチ出力ループバック・DSP処理用）
- **テスト**: `pytest`
- **パッケージング**: `PyInstaller`（または `Nuitka`）

---

## 7. GitHub Actions ビルド・リリース戦略 (`.github/workflows/build.yml`)

FileHub のワークフローを参考に、以下のマルチプラットフォーム自動ビルドを構築します。

1. **トリガー**: `push` (mainブランチ), `pull_request`, タグプッシュ (`v*.*.*`)
2. **テストジョブ (`test`)**:
   - Ubuntu / Windows 上で `pytest` を実行し、DB・セット管理・Bluetooth 1台制限ロジック等を検証。
3. **ビルドマトリクス (`build`)**:
   - **Windows (`windows-latest`)**: PyInstaller で単一実行ファイル（`AudioHub-Windows-x64.exe`）またはポータブル ZIP を生成。
   - **Linux x86_64 (`ubuntu-latest`)**: AppImage または `.deb` / tar.gz バイナリ（`AudioHub-Linux-x64.tar.gz`）を生成。
   - **Linux ARM64 / Raspberry Pi (`ubuntu-24.04-arm` 等)**: Raspberry Pi OS (64-bit) 向けバイナリ（`AudioHub-Linux-arm64.tar.gz`）を生成。
4. **リリースジョブ (`release`)**:
   - タグプッシュ時に GitHub Releases へ各OS向けの成果物を自動アップロード。

---

## 8. 開発ロードマップ（フェーズ分け）

- **Phase 1: 基盤構築（MVP）**
  - FileHub 準拠のプロジェクト骨組み作成（`main.py`, `db.py`, `config.py`, `i18n.py`, `single_instance.py`, `tray.py`）
  - OS別オーディオデバイス一覧取得、基本音量調整、カスタム名設定
  - GitHub Actions による自動テスト・ビルドパイプラインの開通
- **Phase 2: マルチデバイス出力＆セット機能**
  - 有線複数台＋Bluetooth 1台制限のルーティング実装（Linux PipeWire / Windows WASAPI）
  - 出力セットの保存・切替、セット内個別音量調整、個別遅延補正
- **Phase 3: EQ・高度な出力設定＆永続化**
  - グラフィック/パラメトリック EQ、プリアンプ、リミッターの実装
  - アプリ終了後の設定維持（PipeWire設定書き出し / トレイ常駐＆スタートアップ自動適用）
- **Phase 4: 入力管理＆便利機能**
  - マイク入力ゲイン、ノイズ抑制・ノイズゲート、マイクモニタリング、入力セット
  - アプリ別ミキサー、グローバルホットキー、自動切替ルール、JSONバックアップ